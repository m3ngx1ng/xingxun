#!/bin/bash
# 初始化并挂接 XINGXUN 持久化数据目录。

set -e

DATA_ROOT="${XINGXUN_DATA_ROOT:-/data/xingxun}"
LOCK_FILE="$DATA_ROOT/.init.lock"

mkdir -p "$DATA_ROOT"
exec 9>"$LOCK_FILE"
flock 9

seed_and_link() {
    local source_dir="$1"
    local data_dir="$2"

    mkdir -p "$data_dir"

    if [ -L "$source_dir" ]; then
        if [ "$(readlink -f "$source_dir")" = "$(readlink -f "$data_dir")" ]; then
            return
        fi
        rm -f "$source_dir"
    fi

    if [ -d "$source_dir" ]; then
        cp -an "$source_dir"/. "$data_dir"/
        rm -rf "$source_dir"
    fi

    ln -s "$data_dir" "$source_dir"
}

seed_and_link /code/backend/app/dicts "$DATA_ROOT/app-dicts"
seed_and_link /code/backend/xingxun-npoc/xing/plugins "$DATA_ROOT/npoc/plugins"
seed_and_link /code/backend/xingxun-npoc/xing/dicts "$DATA_ROOT/npoc/dicts"
seed_and_link /code/backend/xingxun-npoc/xing/database "$DATA_ROOT/npoc/database"
seed_and_link /code/backend/app/tmp "$DATA_ROOT/tmp"
seed_and_link /code/backend/app/tmp_screenshot "$DATA_ROOT/screenshots"

# 修正已确认损坏的内置指纹规则；保留用户字典中的其他内容。
python3 - "$DATA_ROOT/app-dicts/webapp.json" <<'PY'
import json
import os
import sys
import tempfile

path = sys.argv[1]
if os.path.isfile(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)

    phpmyadmin = data.get("phpMyAdmin")
    if isinstance(phpmyadmin, dict):
        fixed_rule = (
            'header="set-cookie: phpmyadmin_https" || '
            'body="-1010568750" || body="-476231906" || '
            'body="PMA_VERSION" || body="PMA_sendHeaderLocation(" || '
            'body="phpmyadmin.css.php" || body="pma_absolute_uri"'
        )
        if phpmyadmin.get("fofa_rule") != fixed_rule:
            phpmyadmin["fofa_rule"] = fixed_rule
            fd, temp_path = tempfile.mkstemp(
                prefix="webapp.", suffix=".tmp", dir=os.path.dirname(path)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, ensure_ascii=False, indent=4)
                    handle.write("\n")
                os.replace(temp_path, path)
                print("已修正phpMyAdmin内置指纹规则")
            finally:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
PY

if [ ! -s "$DATA_ROOT/config.yaml" ]; then
    cp /code/backend/config.yaml "$DATA_ROOT/config.yaml"
fi
