import { bounded, object } from "./runtime-memory.mjs";

const field = (description, maxLength = 100) => ({
  type: "string",
  minLength: 1,
  maxLength,
  description,
});
const parameters = (properties) => ({
  type: "object",
  properties,
  required: Object.keys(properties),
  additionalProperties: false,
});
const output = {
  schema: { type: "string" },
  render: (_args, value) => [{ type: "text", text: value }],
};

function terms(input) {
  const words =
    input.toLowerCase().match(/[a-z0-9_]+|[\p{Script=Han}]+/gu) || [];
  return [
    ...new Set(
      words.flatMap((word) => {
        if (!/\p{Script=Han}/u.test(word) || word.length < 2) return [word];
        return [
          word,
          ...Array.from({ length: word.length - 1 }, (_, i) =>
            word.slice(i, i + 2),
          ),
        ];
      }),
    ),
  ];
}

const canonical = (value) =>
  Array.isArray(value)
    ? value.map(canonical)
    : object(value)
      ? Object.fromEntries(
          Object.keys(value)
            .sort()
            .map((key) => [key, canonical(value[key])]),
        )
      : value;
const key = (value) => JSON.stringify(canonical(value));

export function registerPlanTools(ctx, rows, allowed) {
  const entries = new Map(rows.map((row) => [row.name, row]));
  const staged = [];
  const lookup = (name) => {
    const row = entries.get(name);
    if (!row) throw new Error("当前授权目录没有这项能力。");
    return row;
  };
  function register(name, description, schema, execute) {
    if (allowed.has(name)) throw new Error("Duplicate planning tool.");
    allowed.add(name);
    ctx.tools.register({
      name,
      description,
      parameters: schema,
      output,
      async execute(args) {
        bounded(args, 65536);
        return JSON.stringify(execute(args));
      },
    });
  }
  function step(name, args) {
    const row = lookup(name);
    if (!object(args)) throw new Error("操作参数应为对象。");
    const schema = row.parameters;
    const missing = (schema.required || []).filter(
      (prop) => !Object.hasOwn(args, prop),
    );
    if (missing.length) throw new Error("该操作还需提供 " + missing.join("、"));
    if (
      schema.additionalProperties === false &&
      Object.keys(args).some(
        (prop) => !Object.hasOwn(schema.properties || {}, prop),
      )
    )
      throw new Error("操作含有不支持的参数，请先查询 tool_describe。");
    return { capability: name, arguments: args };
  }
  function stage(name, args) {
    const request = step(name, args);
    if (!staged.some((other) => key(other) === key(request))) {
      if (staged.length >= 4) throw new Error("每次最多安排四项业务操作。");
      staged.push(request);
    }
    return {
      staged: name,
      message: "已加入待提交计划。尚无执行结果。请提交计划，由平台核对并办理。",
    };
  }
  register(
    "tool_search",
    "按名称、标识或业务关键词查找当前账号可用的业务能力。",
    parameters({ query: field("业务关键词或能力标识", 160) }),
    ({ query }) => {
      if (typeof query !== "string" || !query.trim() || query.length > 160)
        throw new Error("请输入业务关键词。");
      const words = terms(query);
      return rows
        .map((row) => {
          const text = [row.name, row.title, row.description]
            .join(" ")
            .toLowerCase();
          const score =
            (row.name === query ? 10000 : 0) +
            words.reduce(
              (n, word) => n + (text.includes(word) ? word.length : 0),
              0,
            );
          return { row, score };
        })
        .filter((hit) => hit.score > 0)
        .sort(
          (a, b) => b.score - a.score || a.row.name.localeCompare(b.row.name),
        )
        .slice(0, 8)
        .map(({ row }) => ({
          name: row.name,
          title: row.title,
          description: row.description,
        }));
    },
  );
  register(
    "tool_describe",
    "查看一项已授权能力的业务含义、确认级别和完整参数。",
    parameters({ name: field("能力标识") }),
    ({ name }) => {
      const { title, description, level, parameters: schema } = lookup(name);
      return { name, title, description, level, parameters: schema };
    },
  );
  register(
    "tool_call",
    "把已授权能力及其参数加入待办理计划。平台在提交后通过业务网关核验并执行。",
    parameters({
      name: field("能力标识"),
      arguments: { type: "object", description: "符合该能力定义的业务参数" },
    }),
    (args) => stage(args.name, args.arguments),
  );
  for (const row of rows.filter((entry) => entry.core)) {
    register(
      row.name.replace(".", "_"),
      row.title + "。" + row.description + "。加入待办理计划。",
      row.parameters,
      (args) => stage(row.name, args),
    );
  }
  return (plan) => {
    if (
      !object(plan) ||
      (!Array.isArray(plan.steps) && plan.steps !== undefined) ||
      (plan.reply !== undefined && typeof plan.reply !== "string")
    )
      throw new Error("请提交含 reply 字符串和 steps 数组的计划。");
    if (!Object.hasOwn(plan, "reply") && !Object.hasOwn(plan, "steps"))
      throw new Error("缺少计划内容。");
    const combined = [...staged];
    for (const proposed of plan.steps || []) {
      if (!object(proposed))
        throw new Error("步骤应包含 capability 和 arguments。");
      const request = step(proposed.capability, proposed.arguments || {});
      if (!combined.some((other) => key(other) === key(request)))
        combined.push(request);
    }
    if (combined.length > 4) throw new Error("每次最多安排四项业务操作。");
    return { reply: plan.reply || "", steps: combined };
  };
}
