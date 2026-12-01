// Generic tasks submit a result. Only a platform-created planner receives a capability directory.
import {
  initialContext,
  fail,
  object,
  bounded,
  limitedSteps,
} from "./runtime-memory.mjs";
import { registerPlanTools } from "./plan-tools.mjs";
export const inject = ["tools"];
export async function apply(ctx) {
  const context = await initialContext();
  if (context.mode !== "task" || typeof context.json_mode !== "boolean") fail();
  const allowed = new Set(["submit_task_result"]);
  const finish = context.planning_catalog
    ? registerPlanTools(ctx, context.planning_catalog, allowed)
    : null;
  ctx.tools.guard((exec) =>
    allowed.has(exec.name)
      ? undefined
      : "This task has not authorized that tool.",
  );
  limitedSteps(ctx);
  let submitted = 0;
  ctx.tools.register({
    name: "submit_task_result",
    description:
      "Return the complete final requested text or JSON value. This only submits an in-memory answer and performs no business action.",
    parameters: {
      type: "object",
      properties: { text: { type: "string", minLength: 1, maxLength: 262144 } },
      required: ["text"],
      additionalProperties: false,
    },
    output: {
      schema: { type: "string" },
      render: (_args, value) => [{ type: "text", text: value }],
    },
    async execute(args) {
      if (
        !object(args) ||
        Object.keys(args).join(",") !== "text" ||
        typeof args.text !== "string" ||
        !args.text.trim() ||
        ++submitted > 8
      )
        fail();
      bounded(args);
      let text = args.text;
      if (context.json_mode) {
        const value = JSON.parse(text);
        if (finish) text = JSON.stringify(finish(value));
      }
      return JSON.stringify({ ontology_task_result: "1.0", text });
    },
  });
}
