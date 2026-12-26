# 交付和收割共用冻结目录的命名和查找规则。

delivery_artifact_name() {
  local name
  name=$("${LOOM_PY:-python3}" -c 'import sys,tomllib;t=tomllib.load(open(sys.argv[1],"rb"));print(t["task"]["name"].replace("/","__"))' "$1/task.toml") || return
  case "$name" in
    ""|.|..) printf '无效的题包产出名：%s\n' "$1/task.toml" >&2; return 1 ;;
  esac
  printf '%s\n' "$name"
}

# 与 env.sh 一样，以类别入口为默认 LOOM_ROOT，再读该入口的配置。
delivery_load_campaign() {
  local profile=$1/loom.env status profile_python probe profile_error
  export LOOM_ROOT=$1
  if [ -f "$profile" ]; then
    if [ ! -r "$profile" ]; then
      printf '无法读取类别配置：%s\n' "$profile" >&2
      return 1
    fi
    . "$profile" >&2 || {
      status=$?
      # [ 条件 ] && export ... 等可选配置可以把有效的根留在环境里并返回 1。
      if [ "$status" -ne 1 ]; then
        printf '无法载入类别配置：%s\n' "$profile" >&2
        return "$status"
      fi
    }
  elif [ -L "$profile" ]; then
    # -f 对悬空链接和无权解析的链接都返回假。只有确认目标缺失或不是普通文件，才沿用默认根。
    probe='
import os, stat, sys
try:
    mode = os.stat(sys.argv[1]).st_mode
except (FileNotFoundError, NotADirectoryError):
    sys.exit(0)
except OSError as error:
    sys.exit(str(error))
sys.exit(stat.S_ISREG(mode))
'
    profile_python=${LOOM_PY:-python3}
    status=0
    profile_error=$("$profile_python" -c "$probe" "$profile" 2>&1) || status=$?
    # 只在解释器无法启动时回退。权限错误等探测结果仍然阻止发布。
    if [[ "$status" = 126 || "$status" = 127 ]] && [ "$profile_python" != python3 ]; then
      status=0
      profile_error=$(python3 -c "$probe" "$profile" 2>&1) || status=$?
    fi
    if [ "$status" -ne 0 ]; then
      [ -z "$profile_error" ] || printf '%s\n' "$profile_error" >&2
      printf '无法解析类别配置：%s\n' "$profile" >&2
      return 1
    fi
  fi
  if [ -z "${LOOM_ROOT:-}" ]; then
    printf '类别配置未提供有效的 LOOM_ROOT：%s\n' "$profile" >&2
    return 1
  fi
}

delivery_storage_root() (
  delivery_load_campaign "$1" || return
  printf '%s\n' "${LOOM_ROOT:?}"
)

# 类别入口可以保留旧批次，配置的实际存储还可能包含另外的冻结副本。
delivery_collect_roots() {
  local entry storage
  DELIVERY_ROOTS=()
  [ -n "$1" ] || return 0
  for entry in "$1"/*/; do
    [ -d "$entry" ] || continue
    entry=${entry%/}
    DELIVERY_ROOTS+=("$entry")
    case "${entry##*/}" in
      [0-9][0-9]-*)
        if ! storage=$(delivery_storage_root "$entry"); then
          printf '无法解析类别冻结根：%s\n' "$entry" >&2
          return 1
        fi
        if [ ! "$entry" -ef "$storage" ]; then
          DELIVERY_ROOTS+=("$storage")
        fi
        ;;
    esac
  done
}

# 预览只需要车道配置里的 Python，无需初始化闸门环境。
delivery_preview_name() (
  delivery_load_campaign "$2" || return
  export PATH="$LOOM_ROOT/bin:${LOOM_VENV:+$LOOM_VENV/bin:}$PATH"
  delivery_artifact_name "$1"
)

# 守护以父目录扫描 NN-* 类别。直接交付没有显式车道根时也使用这个布局。
delivery_lane_root() {
  local campaign
  if [ -n "${2:-}" ]; then
    readlink -f -- "$2"
    return
  fi
  # 先看入口路径上的类别名。只解析父目录，保留符号链接所在的战役。
  campaign=${1%/}
  case "${campaign##*/}" in
    [0-9][0-9]-*) ;;
    *) campaign=$(readlink -f -- "$1") || return ;;
  esac
  case "${campaign##*/}" in
    [0-9][0-9]-*) readlink -f -- "$(dirname -- "$campaign")" ;;
  esac
}

delivery_is_frozen() {
  local heading entry
  [ -d "$1" ] || return 1
  if delivery_target_occupied "$1/SHA256SUMS" || delivery_target_occupied "$1/ACCEPTANCE.md"; then
    [ -f "$1/SHA256SUMS" ] && [ -s "$1/SHA256SUMS" ] &&
      [ -f "$1/ACCEPTANCE.md" ] && [ -s "$1/ACCEPTANCE.md" ] || return 1
    heading=$(head -n 1 -- "$1/ACCEPTANCE.md") || return
    # 对已知的验收写入器检查结尾，避免把写到一半的记录当成完成。
    # 其他旧验收记录没有统一的 Markdown 结尾。
    case "$heading" in
      '# 验收记录 · '*) [[ $(tail -n 1 -- "$1/ACCEPTANCE.md") == '```' ]] ;;
      '# 验收说明 · '*) [[ $(tail -n 2 -- "$1/ACCEPTANCE.md") == '- 判分口径:我们自己算分 '* ]] ;;
      *) return 0 ;;
    esac
    return
  fi

  # 旧收割按 delivery 中的实物目录记账。没有新式凭据的旧副本仍可查重，
  # 但空目录以及含工作包布局而缺少交付凭据的目录可能是中断残留。
  # 程序重建的旧入口也曾直接复制原生布局到目标批次。
  for entry in task.toml instruction.md environment solution tests arms evidence records meta.json \
               tasks blobs images runs gates; do
    if delivery_target_occupied "$1/$entry"; then
      return 1
    fi
  done
  # 题包说明或许可证可能先于主体写出，不能单独作为交付凭据。
  [ -n "$(find "$1"/. -type f ! -name README.md ! -name LICENSE.md -printf x -quit)" ]
}

delivery_target_occupied() {
  [ -e "$1" ] || [ -L "$1" ]
}

# 在传入的实际类别根中按完整名称查询。批次名也可以以点开头。
delivery_existing_artifact() (
  local name=$1 root copy
  shift
  shopt -s dotglob
  for root in "$@"; do
    for copy in "${root%/}"/delivery/*/"$name"; do
      if delivery_is_frozen "$copy"; then
        printf '%s\n' "$copy"
        return 0
      fi
    done
  done
  return 1
)
