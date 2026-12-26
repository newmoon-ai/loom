# 09-test-eng 的原料笔记：什么样的超集镜像能出这一类的题

统一输入只有一个超集镜像 id（`$DOCS/MATERIAL.md`）。下面每条都给命令 —— **在镜像里量，不要凭印象**：
`docker run --rm --network none <tag> bash -lc '…'`。这份笔记里没有任何实测数字，数字要你自己跑出来。

## 适合的形状

1. **契约清晰的库**：有稳定的公开 API，而且文档把语义写了（不只是签名）。
   `go doc ./... | wc -l`、`python -c 'import pydoc,sys;…'`、`ls doc docs man *.md`；
   数一下「导出符号数」和「其中有文档的比例」。只有签名没有语义的仓，契约推不出来，题会变成猜。
2. **测试覆盖有明显缺口**：上游套件存在但薄。数测试函数：`grep -rc '^func Test' --include='*_test.go' .`、
   `grep -rc '^def test_' --include='test_*.py' .`；离线有覆盖率插件就跑一次（`go test -cover ./...`），
   覆盖率低的那个包就是候选被测单元。**缺口是好事**：它说明上游测试抄回来也不够。
3. **语义面够宽，凑得出 12 个变异体 × ≥4 类**。粗数一下被测单元里的可变异点：
   `grep -cE '(<=|>=|< |> )' <unit>`（边界）、`grep -cE 'err != nil|raise |except ' <unit>`（错误路径）、
   `grep -cE 'Lock\(\)|sync\.|threading|async ' <unit>`（并发）、`grep -cE 'defer |close\(|with ' <unit>`（资源）。
   四类里有三类数到个位数，就该换单元。
4. **挖空之后仓里其余部分还能构建**：`cp -a` 到临时目录，把被测单元的函数体换成 `panic("not implemented")`，
   再跑一次构建；跑不过说明被测单元是整个仓的地基，求解者连编译都做不到。
5. **写得出第二个独立合规实现**：契约只依赖公开面（不是「调用这些私有函数」），而且单元规模能被重写
   （`wc -l <unit>`，几百行量级最舒服）。
6. **`deflake` 子类型额外要求：契约里有确定性接缝** —— 时钟、随机源、并发度能从公开面注入
   （`grep -nE 'time\.Now|rand\.|Clock|now time\.Time|option' <unit>`）。只有私有接缝就只能贴实现写测试，这一类不收。
7. **跑得快**：`time <test_cmd>` 单包跑一次。语料十几条 × 六条臂 × 3 次确定性，这个墙钟会被乘到 200 倍以上。

## 必须查的那一条：镜像里有没有同功能实现

这是本类的头号塌缩路径 —— 求解者只要找到一份能通过语料的实现，录一遍 golden 就满分。**按功能查，不按名字查**：

```bash
go env GOROOT GOMODCACHE GOCACHE                 # Go：三个都要翻
ls $GOROOT/src/<被测包名> 2>/dev/null            # 标准库里有没有同一个包
find $GOMODCACHE -maxdepth 3 -type d -name '<repo>@*'   # 模块缓存里有没有本仓自己的发布版
grep -rl '<被测单元里一个独特的导出符号>' $GOMODCACHE --include='*.go' | head
ls -d vendor */vendor 2>/dev/null; ls $GOROOT/pkg 2>/dev/null   # vendor 与预编译归档
ldconfig -p | grep -iE '<契约关键词>|<同义词>'    # C/C++ 共享库
dpkg -l | grep -iE '<关键词>'; pip list 2>/dev/null | grep -iE '<关键词>'
find / -xdev -iname '*<算法或契约名>*' 2>/dev/null | head -20
cd <workspace> && git log --oneline | wc -l       # .git 历史本身就是答案
```

把契约的核心名词换成**同义词**再搜一遍（04 的 argon2 事故就是这么漏掉 `libsodium` 的：名字完全不同，
`crypto_pwhash` 就是 Argon2）。查到的东西写进 `candidate.json` 的 `same_function_risks`，实现阶段连头文件、
`.pc`、静态库、预编译归档一起删掉，删完用 `solution` 臂自证没删坏。

**本类第一条在跑的线是 `golang__time`**，它正好踩在这个风险上：Go 的工具链自带标准库源码与构建缓存，
`golang.org/x/*` 这类库又常常作为别的依赖出现在模块缓存里。上面前五条命令要先跑一遍再谈选题 ——
**这是待测事实，不是已测事实**。

## 直接放弃

- 同功能实现清不掉，或清掉之后 `solution` 臂就挂（被测单元是构建链的一部分）。
- 行为由外部服务、网络、真实硬件或真实时钟决定，**且公开面里没有注入接缝**。
- 文档几乎为零、使用点也没有：契约不可推断，题变成猜，可推断性红线过不去。
- 契约就是一个有名字的公开标准，模型背得出来，又没有足够的 `invented` 行为可以把分数压上去。
- 只能靠改公开签名才造得出差异的单元（变异体必须保持签名与可编译）。
- 上游套件已经把所有想得到的变异体杀光，而题面必然把它交出去（抄回来就满分）。
- 单包测试跑一次就要几分钟；或者构建在 `--network none` 下跑不起来。
- 许可不兼容、含个人数据、与已出过题的仓撞车（每仓至多 3 道题且分属不同类别）。
