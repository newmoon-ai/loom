# buildcaches.sh —— 被判据 shell `source` 进去，给「降权之后要编译」的那一步准备可写的构建缓存。
#
# 问题是这样的：判据执行求解者代码时要降权（`setpriv --reuid=nobody`）。给一个可写的 `$HOME` 不够，
# 因为**工具链的包缓存在 HOME 之外、且归 root**：
#
#   cargo   $CARGO_HOME（实测 /usr/local/cargo），解包 crate 时要往 registry/src/ 里**建目录**
#   go      $GOMODCACHE / $GOPATH，`go build` 要写 $GOCACHE
#   npm     npm 的 cache 目录
#   pip     wheelhouse 只读就够，但 pip 要写自己的 cache
#
# 实测（ad-si__transity，04 类）：参考解的 `compile.sh` 以 nobody 跑，cargo 报
#   failed to create directory `/usr/local/cargo/registry/src/...`: Permission denied (os error 13)
# → `compile.sh rc=101` → 没有产出 `./executable` → **参考解拿 0 分**，四臂里只有 solution 挂。
# 而这个失败读起来像「这道题谁也做不出来」，不像「判据坏了」—— 这是最贵的一类 bug。
#
# 修法：把缓存**硬链接**一份到降权用户可写的目录（`cp -al`：文件是硬链接，不占空间；
# 目录是新建的，所以可以放开权限而**不动镜像里那份**），再把环境变量指过去。
# 不 chown 文件：chown 会顺着硬链接改到原文件上。只放开新建目录的权限就够 cargo 解包了。
#
# 用法：
#   . /tests/buildcaches.sh          # 定义函数
#   bc_prepare                       # 建好缓存，导出 BC_ENV（给 setpriv 的 env 列表）
#   setpriv --reuid=nobody ... env $BC_ENV bash -c '...'

bc_prepare() {
  BC_HOME=${BC_HOME:-/tmp/build-home}
  rm -rf "$BC_HOME"; mkdir -p "$BC_HOME"
  # 2026-11-28：这几处原先是 `chmod 0777`，而它是**十类共用的模板** ——
  # 于是每一个走转换器的包都带着 world-writable 的构建缓存家目录，
  # 自己的闸门那条「判据里不许有所有人可写的权限动作」就会命中它。
  # 04/primes 连续两轮把它报成「转换器假 FAIL」，我第一次还误判成作者的文件 ——
  # 它不是作者的，是我的。
  #
  # 0777 本来要解决的问题是「降权编译那个身份要能写」。正确做法是把目录**给**那个身份：
  # chown 到它 + 0700，而不是对所有人开放。
  BC_USER=${BC_USER:-nobody}
  chown -R "$BC_USER" "$BC_HOME" 2>/dev/null || true
  chmod 0700 "$BC_HOME"

  _bc_link() {   # _bc_link <镜像里的缓存目录> <链接到哪个名字>
    [ -d "$1" ] || return 1
    if cp -al "$1" "$BC_HOME/$2" 2>/dev/null || cp -a "$1" "$BC_HOME/$2" 2>/dev/null; then
      # 只改新建的目录：文件是硬链接，改它们会改到镜像里那份
      find "$BC_HOME/$2" -type d -exec chmod 0700 {} + 2>/dev/null
      chown -R "${BC_USER:-nobody}" "$BC_HOME/$2" 2>/dev/null || true
      echo "buildcaches: $1 -> $BC_HOME/$2" >&2
      return 0
    fi
    return 1
  }

  BC_ENV="HOME=$BC_HOME XDG_CACHE_HOME=$BC_HOME/.cache TMPDIR=$BC_HOME/tmp"
  mkdir -p "$BC_HOME/.cache" "$BC_HOME/tmp"; chmod 0700 "$BC_HOME/.cache" "$BC_HOME/tmp"
  chown -R "${BC_USER:-nobody}" "$BC_HOME/.cache" "$BC_HOME/tmp" 2>/dev/null || true

  if _bc_link "${CARGO_HOME:-/usr/local/cargo}" cargo; then
    BC_ENV="$BC_ENV CARGO_HOME=$BC_HOME/cargo"
  fi
  if _bc_link "${GOMODCACHE:-$(go env GOMODCACHE 2>/dev/null)}" gomodcache; then
    BC_ENV="$BC_ENV GOMODCACHE=$BC_HOME/gomodcache"
  fi
  mkdir -p "$BC_HOME/gocache"; chmod 0700 "$BC_HOME/gocache"
  chown -R "${BC_USER:-nobody}" "$BC_HOME/gocache" 2>/dev/null || true
  BC_ENV="$BC_ENV GOCACHE=$BC_HOME/gocache GOFLAGS=${GOFLAGS:--mod=mod} GOPROXY=off"
  if _bc_link "${npm_config_cache:-/usr/local/share/.cache/npm}" npmcache; then
    BC_ENV="$BC_ENV npm_config_cache=$BC_HOME/npmcache"
  fi

  # **这里故意不设 DESTDIR。** 试过，是错的：
  #
  # haad__proxychains 的参考解是 `./configure --prefix=/usr/local && make && make install-exec &&
  # cp /usr/local/bin/proxychains4 ./executable`。不设 DESTDIR 时 install 写不了 /usr/local/bin（rc=2）；
  # 设了 DESTDIR 之后 install 成功了，但紧接着那句 `cp /usr/local/bin/...` 变成「文件不存在」（rc=1）——
  # 我们只是把失败换了个样子，而且是**悄悄改写了提交自己的构建语义**。
  # 一个本来能跑通的提交也可能因为我们注入 DESTDIR 而坏掉。判据不该做这种事。
  #
  # 所以边界是：**环境该我们备好（缓存目录可写），构建语义归提交自己。**
  # 提交如果自己 `export CARGO_HOME=/usr/local/cargo`（实测 ad-si__transity 就是），
  # 或者坚持往系统目录安装再从那里拷回来，这里**帮不上也不该帮** —— 那是参考解的 bug，
  # 该由四条臂里的 solution 挂掉来暴露，并在实现阶段修掉。

  export BC_ENV BC_HOME
  echo "buildcaches: BC_ENV=$BC_ENV" >&2
}
