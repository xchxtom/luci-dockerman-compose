#!/bin/sh
# ---------------------------------------------------------------------------
# luci-app-dockerman / docker compose 后台任务执行器
#
# 用法:
#   compose-job.sh <key> <workdir> <docker_host> <action> <rmdir:0|1> -- <cmd...>
#
# 说明:
#   - 所有输出写入 /var/run/dockerman-compose/<key>.log，前端按偏移量增量读取
#   - 状态写入 /var/run/dockerman-compose/<key>.status
#       line1: running | done | failed
#       line2: pid（running）或 退出码（done/failed）
#       line3: 动作名
#       line4: 时间
# ---------------------------------------------------------------------------

KEY="$1"
WD="$2"
DHOST="$3"
ACTION="$4"
RMDIR="$5"
shift 5
[ "$1" = "--" ] && shift

STATE_DIR="/var/run/dockerman-compose"
LOG="$STATE_DIR/$KEY.log"
ST="$STATE_DIR/$KEY.status"

mkdir -p "$STATE_DIR"

: > "$LOG"
{
	printf '▶ 操作: %s\n' "$ACTION"
	printf '▶ 目录: %s\n' "$WD"
	printf '▶ 命令: %s\n' "$*"
	printf '▶ 时间: %s\n\n' "$(date '+%Y-%m-%d %H:%M:%S')"
} >> "$LOG"

printf 'running\n%s\n%s\n%s\n' "$$" "$ACTION" "$(date '+%Y-%m-%d %H:%M:%S')" > "$ST"

if ! cd "$WD" 2>/dev/null; then
	printf '✖ 无法进入目录: %s\n' "$WD" >> "$LOG"
	printf 'failed\n1\n%s\n%s\n' "$ACTION" "$(date '+%Y-%m-%d %H:%M:%S')" > "$ST"
	exit 1
fi

[ -n "$DHOST" ] && export DOCKER_HOST="$DHOST"

"$@" >> "$LOG" 2>&1
RC=$?

# 清理成功后按需删除项目目录
if [ "$RMDIR" = "1" ] && [ "$RC" = "0" ]; then
	printf '\n▶ 删除项目目录: %s\n' "$WD" >> "$LOG"
	cd / && rm -rf "$WD" && printf '✔ 目录已删除\n' >> "$LOG"
fi

printf '\n' >> "$LOG"
if [ "$RC" = "0" ]; then
	printf '✔ 执行完成\n' >> "$LOG"
	STATE="done"
else
	printf '✖ 执行失败，退出码 %s\n' "$RC" >> "$LOG"
	STATE="failed"
fi

printf '%s\n%s\n%s\n%s\n' "$STATE" "$RC" "$ACTION" "$(date '+%Y-%m-%d %H:%M:%S')" > "$ST"

exit "$RC"
