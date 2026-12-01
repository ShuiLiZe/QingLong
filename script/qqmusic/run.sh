#!/bin/sh
# 青龙入口：凭证放 /ql/data/qqmusic/ck.txt（chmod 600），不写进环境变量表更安全。
# 若已在青龙「环境变量」里配好 QQMUSIC_CK，则优先用它。
DIR=$(cd "$(dirname "$0")" && pwd)
if [ -z "$QQMUSIC_CK" ] && [ -f /ql/data/qqmusic/ck.txt ]; then
    QQMUSIC_CK=$(cat /ql/data/qqmusic/ck.txt)
    export QQMUSIC_CK
fi
: "${QQMUSIC_DATA_DIR:=/ql/data/qqmusic}"
export QQMUSIC_DATA_DIR
exec python3 "$DIR/qqmusic_checkin.py" "$@"
