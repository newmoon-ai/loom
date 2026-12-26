写一个 `/workspace/greet.sh`，接一个参数，打印 `hello <参数>`（行尾有换行）。

- 没有参数时打印 `usage: greet.sh NAME` 到 stderr，退出码 2。
- 参数是 `--version` 时打印 `greet 1.0`，退出码 0。
