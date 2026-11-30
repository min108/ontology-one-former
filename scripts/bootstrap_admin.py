"""One-time initial administrator creation; password is read from the terminal."""

from pathlib import Path
import argparse, getpass, sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.security.store import bootstrap_superadmin, control_connection, normalize_username, verify_password
from backend.infra.migrations import run_migrations

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="初始化首位集团超级管理员，不输出或保存明文密码。")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password-stdin", action="store_true", help="从管道读取单行初始密码")
    args = parser.parse_args()
    if args.password_stdin:
        password = sys.stdin.readline(131).rstrip("\r\n")
    else:
        password = getpass.getpass("初始密码（至少12位，含英文字母和数字）：")
        if password != getpass.getpass("再次输入密码："):
            raise SystemExit("两次密码不一致。")
    run_migrations()
    ident = bootstrap_superadmin(args.username, password)
    if args.password_stdin:
        with control_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT username,password_hash FROM sec_users WHERE id=%s AND is_superadmin=1 AND is_active=1", (ident,)
            )
            row = cur.fetchone()
        if (
            not row
            or row["username"] != normalize_username(args.username)
            or not verify_password(password, row["password_hash"])
        ):
            raise SystemExit("首次账号已存在，请使用原账号及密码继续安装。")
    print("初始化完成。已存在超管时不会覆盖账户；可在账号安全中主动修改初始密码。账户标识：" + str(ident))
