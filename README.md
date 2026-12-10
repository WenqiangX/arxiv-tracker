# arXiv Tracker

根据 `Paper_Reading.txt` 里的历史阅读记录，每周从 arXiv **cs.CV** 和 **cs.RO** 的 recent 列表里筛出你可能感兴趣的论文，并提供一个本地网页来确认。确认通过的论文会自动进入历史偏好集，下一周的排序就会更准。

三个页面：**本周筛选**（确认新论文）、**论文库**（tag 云 + 按 tag/时间浏览收藏 + 相关论文侧栏）、**趋势与展望**（每个 tag 的发展趋势和潜力方向）。深色浅色都有，右上角切换。

macOS / Linux 和 Windows 都能跑，命令完全一样。论文库放在一个可以直接拷来拷去的文件里（`papers.jsonl`），两台机器各自改过之后能自动合并 —— 见[两台机器之间同步](#两台机器之间同步)。

## 快速开始

只需要 Python 3.9+。

```bash
git clone https://github.com/WenqiangX/arxiv-tracker.git
cd arxiv-tracker
./setup.sh                       # 建 .venv，装 scikit-learn 和 flask
```

然后准备自己的阅读记录：把你的历史记录按 [Paper_Reading.example.txt](Paper_Reading.example.txt) 的格式存成 `Paper_Reading.txt` 放在项目根目录（一条一块，链接 + 一行中文备注）。没有历史记录也能跑，只是前几周的排序会差一些 —— 在网页上标几十篇之后就起来了。

```bash
./arxiv-tracker sync             # 吸收 txt、取英文元数据、打 tag（首次约半分钟）
./arxiv-tracker run --days 7     # 抓取 + 打分 + 生成待确认队列（约 1-2 分钟）
./arxiv-tracker ui --open        # 打开 http://127.0.0.1:5173
```

Windows 上先跑 `setup.cmd`，然后把 `./arxiv-tracker` 换成 `arxiv-tracker.cmd`，其余一字不差；见[在 Windows 上安装](#在-windows-上安装)。

在网页里对每篇论文点「✓ 感兴趣」或「✗ 不感兴趣」。标完一批后点「重新排序」，模型会立刻用新标注把剩下的论文重排一遍（包括原本排在 60 名之外的，也可能被提上来）。

## 在 Windows 上安装

只需要 Python 3.9 或更新的版本（从 [python.org](https://www.python.org/downloads/) 装，安装时**务必勾选 "Add python.exe to PATH"**）。

把整个项目文件夹拷到 Windows 上，然后：

```
setup.cmd
```

这会建好 `.venv` 并装上 `scikit-learn` 和 `flask`，可以重复运行。之后：

| 想做的事 | 命令 |
|---|---|
| 看三个页面 | 双击 `start-ui.cmd` |
| 跑命令 | `arxiv-tracker.cmd sync`、`arxiv-tracker.cmd trends` …… |
| 万一启动脚本不好使 | `.venv\Scripts\python -m tracker ui` |

`start-ui.cmd` 会起服务并自动打开浏览器，关掉窗口（或 Ctrl+C）就停。

**首次在 Windows 上建库**，取决于你手上有什么：

```
rem 情况一：从 macOS 拷了 papers.jsonl 过来（推荐）
arxiv-tracker.cmd incoming     rem 先看一眼这个文件里有什么（只读）
arxiv-tracker.cmd sync

rem 情况二：这台机器上有旧的 data\library.json 和 labels.json
arxiv-tracker.cmd migrate
```

两个脚本都设了 `chcp 65001` 和 `PYTHONUTF8=1`。中文备注和论文标题要靠这个才能正常显示 —— Windows 控制台默认的 cp936 编不出工具要打印的部分字符。

## 两台机器之间同步

### 要拷的就是一个文件

```
arxiv tracker/
  papers.jsonl        <- 拷这个（约 4.3 MB，自带全部内容）
  data/
    library.jsonl     <- 本机权威状态，不要手动替换
    synced.jsonl      <- 上次合并的快照（合并基准）
    meta_cache.json   <- 本机缓存，不用拷
```

`papers.jsonl` 里每篇论文自带标题、摘要、作者、arXiv 提交时间、你的中文备注和 tag，所以**另一台机器不联网、没有缓存也能完整渲染**三个页面。被你标为「不感兴趣」的论文也在里面 —— 不带的话，这边拒过的论文到那边会重新冒出来。

### 流程

两台机器上都是同样几步：

```bash
./arxiv-tracker sync            # 1. 走之前先同步，让 papers.jsonl 是最新的
                                # 2. 把 papers.jsonl 拷到另一台机器，覆盖同名文件
./arxiv-tracker incoming        # 3. 在那台机器上先看这个文件里有什么（只读）
./arxiv-tracker sync            # 4. 确认没问题再真合
```

第 3 步见[拷进来之后先看一眼](#拷进来之后先看一眼)。也可以用 `sync --dry-run`，它会打印完整的合并报告但不落盘。

### 拷进来之后先看一眼

替换完 `papers.jsonl` 直接 `sync` 的话，合并是对的，但你看到的是「合并干了什么」，而不是「这个文件里到底有什么」。想先看后者：

```bash
./arxiv-tracker incoming          # 只读：不写文件、不联网、不碰缓存
./arxiv-tracker incoming --limit 50   # 每节多列几行（默认 15）
./arxiv-tracker incoming --json       # 给脚本用
```

报告分三段：

| 段 | 内容 |
|---|---|
| 文件本身 | 多少条记录、`saved`/`rejected`/`dropped` 各多少、多大、**哪台机器**写的、什么时候写的 |
| 逐条差异 | 对面新增、对面删除（墓碑）、决定变了、备注/tag 变了、只有本机有、本机的删除要带过去 |
| sync 会怎么做 | 合完有多少条、会加多少、会改多少、有哪些冲突 |

第三段是**调用真正的合并逻辑**算出来的，不是另写一份规则去猜，所以不会和 `sync` 的实际结果不一致。

几个它专门会告诉你的情况：

- **这个文件是本机自己导出的**（header 里的机器 id 和本机一样）—— 说明你可能忘了从另一台机器拷，合了也不会有任何变化。
- **文件被截断了** —— header 里写的条数和实际解析出来的行数不一致，大概是拷的时候没拷完。这时候别 sync，重新拷一遍。
- **只有本机有的论文不是删除**。报告里会专门写这句。对面没有这条，意思是**那台机器没见过它**，sync 不会删；真的删除一律是墓碑，在「对面删除」那一节里列着。

和 `sync --dry-run` 的区别：`sync` 会先吸收 `Paper_Reading.txt`，那一步要联网取新论文的元数据、并写 `meta_cache.json`。`incoming` 一个字节都不写。

**建议每次交换文件后，两台机器上都 sync 一次。** 合并基准（`synced.jsonl`）会因此保持新鲜；基准太旧的话，更多字段会落到「两边都改了」的分支，结果仍然正确，只是报告会长一些。

### 合并规则

改动是拿内容和基准比出来的，不靠计数器也不靠时钟 —— 和基准一样就是没改，不一样就是改了。只有**两边都改了同一个字段**时才看时间。

| 情况 | 结果 |
|---|---|
| 只有对面有这条 | 加进来 |
| 只有本机有这条 | 保留 |
| 只有一边改了某字段 | 取改了的那边 |
| 两边都改了同一字段 | `updated` 新的赢，输的一方写进合并报告 |
| 一边手改过 tag，一边是自动结果 | **手改的赢**，不看时间 |
| `added`（收藏时间） | 取较早的 |
| 某边压根没有这条记录 | 当作「那边没见过」，**不当删除** |

最后一条是故意的：`Paper_Reading.txt` 不参与跨机器同步，所以从 txt 里删掉一行**不会**让论文消失。否则「另一台机器上这篇还在」会被误判成「这边删掉了」，把对面的库洗掉。

要真删，在论文库页面点 🗑，或者：

```bash
./arxiv-tracker drop 2510.07773
```

这会写一条删除标记（墓碑），同步后另一台机器上也会删掉。墓碑只留 id 和删除原因，不留标题摘要。

**墓碑一律按「已拒绝」处理。** 删除是比「不感兴趣」更强的否定，所以凡是读「决定」的地方都这样看它：

| 地方 | 墓碑的表现 |
|---|---|
| 本周筛选页 | 出现在「已拒绝」那一栏，并注明是已删除的（不能用 `u` 撤销） |
| 「重新排序」 | 不重新打分，不会再被提回队列 |
| 每周 `run` | 不会重新入队 |
| 排序模型 | 当作**显式负例**，和 `rejected` 同等待遇（权重 4 倍于普通背景论文） |
| PDF 下载器 | 不下载；先下过的不删，等你统一清理 |

`sync` 会在报告里打印墓碑的篇数，所以命令行上一眼能看到这些都同步到了。

要恢复一篇删掉的论文，在本周筛选页点「✓ 感兴趣」—— 撤销（`u`）**不会**把墓碑翻回来。
删除是显式动作，不该被一次撤销顺手取消；尤其这篇论文的那一行多半还在 `Paper_Reading.txt` 里，
而 txt 不参与跨机器同步，跟着它复活会让两台机器的库分叉。

**冲突怎么仲裁**：先比 `updated`（都转成 UTC 比），一样就按 `dropped` > `rejected` > `saved`，还一样就按机器 id 的字典序。三级兜底是为了保证两台机器合并出**完全相同**的结果 —— 否则永远收敛不了。合并报告写在 `data/last-merge.json`。

### 查状态

```bash
./arxiv-tracker stats       # 本机 id、三个文件大小、距上次同步有多少改动
./arxiv-tracker incoming    # papers.jsonl 里有什么 + 和本机的逐条差异（只读）
./arxiv-tracker snapshot    # 只刷新 papers.jsonl，不合并
```

`stats` 会提示「距上次同步有 N 条改动」，**拷文件之前**看一眼就知道要不要先 sync；`incoming` 是**拷进来之后**看的。

## 它是怎么工作的

关键一步是**跨语言问题的绕过**：你的笔记是中文，arXiv 摘要是英文。工具不去做中英文匹配，而是用 arXiv API 把你历史上那 730 篇论文的**英文标题和摘要**全部取回来缓存，之后一律英文对英文比较。中文笔记只在界面上作为参考显示。

打分由两个互补信号按排名融合（各占一半）：

| 信号 | 含义 | 捕捉什么 |
|------|------|----------|
| `knn` | 与历史中最相似的 12 篇的平均余弦相似度 | "这篇和我存过的东西是同一个细分方向" |
| `clf` | 逻辑回归把历史论文和本周普通 cs.CV/cs.RO 论文分开后的概率 | "这篇在我关心的维度上不像一篇普通 arXiv 论文" |

文本特征是 TF-IDF（1-2 gram，标题加权两次，并带上学科标签）。被你明确标记为「不感兴趣」的论文会作为**显式负例**，权重是普通背景论文的 4 倍，所以拒绝几篇之后纠偏很快。

## 实际效果

用时间留出法验证：拿你**最早的 584 篇**训练，把**最近的 146 篇**混进本周 1335 篇新论文里（相当于 9.9% 的正例密度），看模型能不能把它们捞出来：

```
precision@20   60.0%   (随机 9.9%)
precision@50   62.0%   (随机 9.9%)
recall@100     38.4%
recall@400     87.7%
留出论文的排名中位数：1481 篇中的第 142 名（前 9.6%）
```

约 **6 倍**于随机。这里的 precision 还是偏保守的下界——背景那 1335 篇里本来就可能有你会喜欢但还没读过的。

## 论文库与 tag

`./arxiv-tracker sync` 把 `Paper_Reading.txt` 和 UI 里接受的论文合并进 `data/library.jsonl`，补上 **arXiv 提交时间**，并给每篇打最多 4 个 tag。

tag 来自 [tracker/vocab.py](tracker/vocab.py) 的**受控词表**（约 76 个），按你要求的三类划分：

| 类别 | 例子 |
|------|------|
| `type` 文章类型 | `algorithm` `survey` `dataset` `benchmark` `simulator` `hardware` `system` `analysis` `software-library` |
| `direction` 技术方向 | `dexterous-hand` `manipulation` `egocentric` `tactile-sensing` `humanoid` `cross-embodiment` `deformable-objects` … |
| `technique` 核心技术 | `vla` `world-model` `diffusion-policy` `flow-matching` `gaussian-splatting` `motion-retargeting` … |

用受控词表而不是让模型自由生成，是因为 tag 云、按 tag 筛选、按 tag 看趋势都要求 **tag 能跨论文复用**。自由生成会把同一个概念拆成「dexterous manipulation」「in-hand dexterity」「multi-finger control」三个互不相干的标签，聚合就没了。

打标规则：标题命中算 4 分，摘要每次命中算 1 分（最多 3 次），再乘以标签的specificity 等级（1-4），所以 `in-hand-manipulation` 会压过泛泛的 `manipulation`。分数低于 4 分（只在摘要里被顺带提了一次）不占名额。每篇最多 1 个 type、2 个 direction、2 个 technique。

**改 tag**：在论文库页面点卡片上的 ✎，或直接改 `data/library.jsonl` 里那一行的 `tags` 字段。改过之后 `tags_source` 会变成 `manual`，以后 `sync`、「重新打标」和**跨机器合并**都不会再覆盖它。要退回自动结果，把 `tags_source` 改回 `auto` 即可。

想调整词表本身就改 `vocab.py`，然后 `./arxiv-tracker sync --retag`（手改过的依然保留）。

## 按系列读：相关论文侧栏

论文库里每张卡片上有个 **⇢ 相关** 按钮，点开右侧抽屉，列出库里跟它相关的文章（标题、作者、arXiv 时间），按相关度排序。点抽屉里的任何一条，抽屉会切换到那一篇 —— 所以可以顺着一条线一直往下读，不用回到列表。`Esc` 或 ✕ 关闭。

抽屉顶上能换排序：**相关度** / **时间接近**（离当前这篇最近的在前，适合看「同一时期大家在做什么」）/ **最新**。

**「相关」由四个信号加权合成**，每条结果都会写明是靠哪个信号找到的：

| 信号 | 权重 | 捕捉什么 |
|------|------|----------|
| 文本相似 | 0.42 | TF-IDF 余弦，和排序用的是同一个向量化器 |
| 共同作者 | 0.22 | 按作者的稀有程度加权 —— 两篇都挂着「Yi Yang」几乎说明不了什么，共享一个只在三篇里出现的名字说明很多 |
| 共同 tag | 0.16 | idf 加权的 Jaccard。`algorithm`（84% 的论文都有）几乎不计分，`tactile-sensing` 计很多 |
| 同一系列 | 0.20 | 标题里是同一个项目名 |

**为什么单独做「系列」这一项**：GigaBrain-WBC-0.5 和 GigaBrain-0 在文本相似度上排第 **637** 名 —— 同一个项目，但一篇讲 VLA、一篇讲人形全身控制，用词几乎不重叠，而且没有共同作者。只有系列信号能把它捞回来（现在排第 5）。

系列的判定不看版本号，而是看**同一个前缀下的名字是否不同**：`GigaBrain-0` / `GigaBrain-0.5M*` / `GigaBrain-WBC-0.5` 是一个系列；两篇都叫 `SPARK:` 的（一篇讲人形重定向、一篇讲后训练）只是撞缩写，不算。这条规则在现在的库上把 13 个真系列全留下、6 个撞缩写的全排除。`Human3R` / `Human4K` 这种维度后缀算名字的一部分，不会被当成版本号剥掉。

分数是**相对的**：40 分的意思是「在这个库里算得上同一条线」，不是概率。低于 12 分不显示 —— 那个量级和「两篇 cs.CV 论文碰巧都提了 manipulation」区分不开。

命令行里也能看：

```bash
./arxiv-tracker related 2510.19430            # 和网页侧栏同一套信号
./arxiv-tracker related 2510.19430 --limit 40
./arxiv-tracker related 2510.19430 --json     # 给脚本用
```

没有预存的邻接表：全库 1549 篇向量化只要 0.3 秒，单次查询约 3 毫秒，所以是每次现算的。存下来反而要多一套跨机器合并的东西，而它完全可以由论文本身推出来。改过 tag、删过论文或 sync 之后，索引会自动重建。

规则有测试：

```bash
.venv/bin/python tests/test_related.py   # 四个信号 + 系列判定 + 边界情况
```

### txt 和论文库的关系

`Paper_Reading.txt` 是**输入渠道**，不是收录范围的权威。

| 情况 | 结果 |
|------|------|
| txt 里新增 | 库里新增（自动取元数据并打标） |
| txt 里删除一行 | **库里保留**。要删请点 🗑 或 `drop`（见[两台机器之间同步](#两台机器之间同步)） |
| txt 里改了备注 | 以 txt 为准（仅限还在收录中的论文） |
| 库里改了 tag | 以库为准，永久保留 |
| UI 接受但还没导出到 txt | 保留，不会被当成"已删除" |
| 已标为不感兴趣，但 txt 里还有那一行 | 保持「不感兴趣」，不会被 txt 翻回来 |
| 已删除（墓碑），但 txt 里还有那一行 | 保持已删除，按「已拒绝」处理；撤销也不会复活 |

第二行是和旧版本**相反**的行为，原因见同步那一节：txt 不跨机器同步，跟着它删会把另一台机器的库洗掉。

最后一行同理 —— 你拒掉的论文多半本来就在 txt 里（它就是从那儿来的），如果「在 txt 里」算作反悔，那这篇论文根本没法拒。

这些规则都有测试：

```bash
.venv/bin/python tests/test_sync.py      # txt 吸收、打 tag、删除语义、墓碑=已拒绝
.venv/bin/python tests/test_merge.py     # 跨机器合并：规则 + 收敛性 + 幂等性
.venv/bin/python tests/test_diff.py      # incoming：差异分类 + 预测和 sync 实际结果一致
.venv/bin/python tests/test_related.py   # 相关论文：四个信号 + 系列判定
.venv/bin/python tests/test_download.py  # PDF 下载：选取规则 + 命名 + 续传 + 截断判定
```

Windows 上用 `.venv\Scripts\python tests\test_sync.py`。

## 下载 PDF

把你收录的论文下载到本地 `pdfs/`，一篇一个文件，命名是 `<arxiv编号>-<标题>.pdf`：

```bash
./arxiv-tracker download                 # 下全部 saved，跳过已经下过的
./arxiv-tracker download --limit 20      # 先下 20 篇试试
./arxiv-tracker download --dry-run       # 只列出会下哪些 + 预计耗时，不联网
./arxiv-tracker download --status        # 已下 / 待下 / 下到一半的
```

**只下你收录的（`saved`）。** 标为「不感兴趣」(`rejected`) 和已删除 (`dropped` 墓碑) 的都不下。
**已经下过的也不会再下** —— 中断之后重跑只补缺口。

### 文件名

```
2612.04860-QLIMB_End-to-End_Whole-Body_Control_for_Quadruped_Loco-Manipulation_and_Balance.pdf
└── 编号 ──┘└─────────────────────── 标题（空格换成 _，过长截断）──────────────────────┘
```

编号在前，所以文件按论文排序而不是按标题的首字母；标题在后，因为一目录纯编号在
访达/资源管理器里没法看 —— 而那才是你真正打开它们的地方。

标题超过 80 字符会在**词的边界**截断，所以看起来是「标题短了」而不是「文件名坏了」。
`/ : * ? " < > |` 这些文件系统不接受的字符会被去掉，结尾的点和空格也会去掉（Windows 会悄悄吞掉它们）。

**判断「下过没有」只看编号，不看标题。** 否则 arXiv 改了标题、或者你刷新了元数据缓存之后，
期望的文件名就变了，24 MB 会被重下一遍。所以论文改名后，已有的文件保持原名，不会重复下载。

已经下过的旧文件（或者标题变了的）可以一次性改名：

```bash
./arxiv-tracker download --rename --dry-run   # 先看会改成什么
./arxiv-tracker download --rename             # 真改
```

同一篇论文如果出现两个文件，`--rename` 会**报告冲突而不动手** —— 自动选一个等于悄悄丢掉一份下载。

**先下载、后打标记的文件不会被删**，留给你统一清理。想知道是哪些：

```bash
./arxiv-tracker download --list-stale    # 只读，一个文件都不动
```

### 断点续传

两层，所以一次跑几小时的任务中间断了也能接上：

| 粒度 | 怎么续 |
|---|---|
| 单个文件内 | 下到一半的存成 `<编号>.pdf.part`，重跑时发 `Range: bytes=N-` 从断点接着下 |
| 整批之间 | 磁盘上没有这个编号的 `.pdf` 就算没下过，所以中断、删文件、换机器都能自然续上 |

`.part` 的名字里**只有编号没有标题**：续传要先找到这个半成品，而标题可能在中途变掉；
标题是在改成最终名字那一刻才加上的。

续传时带 `If-Range: <etag>`：万一这篇论文期间出了新版本，服务器会重发整个文件而不是接着给，
否则两个版本的字节会被拼在一起，拼出一个谁也打不开的 PDF。

`.part` 只有在**字节数对得上、开头是 `%PDF-`、结尾有 `%%EOF`** 之后才会原子改名成 `.pdf`。
光看字节数不够 —— 一个报错页面或者在某个边界断掉的连接，都会留下一个长度看起来合理的文件。
半个 PDF 一旦用了最终文件名，下次就会被当成已完成，永远坏在那儿。

`Ctrl+C` 随时可以停，当前的 `.part` 留在盘上，下次接着下。

### 关于 arXiv 的爬虫策略

间隔默认 **15 秒**，这个数字不是拍的，来自 <https://arxiv.org/robots.txt>：

```
# Indiscriminate automated downloads from this site are not permitted
User-agent: *
Crawl-delay: 15
Allow: /pdf
```

所以：

- **15 秒间隔**（`--sleep` 能调，但低于 15 会打警告）。注意这和 API 的 3 秒**不是一回事**，
  两台主机、两套规则，别混用。
- PDF 从 `arxiv.org/pdf/<id>` 取，正是 robots.txt 里 `Allow` 的路径。
- **不从 `export.arxiv.org` 取** —— 那台主机的 robots.txt 是 `Disallow: /`，它是给 API 用的。
- 带项目自己的 User-Agent，不伪装浏览器。
- 收到 `429` / `503` 按响应里的 `Retry-After` 等，没给就退避到 60 秒。
- 连续失败 5 篇就停下来报错，不对着站点反复敲。
- 串行下载，不并发：15 秒间隔下并发没有任何意义，单连接也是最礼貌的形状。

库里现在 1819 篇 `saved`，按 15 秒算约 **7.6 小时**（`--dry-run` 会把估算打出来）。
慢是设计的一部分，不是性能问题；它可以随时中断、分几天跑完。

```bash
./arxiv-tracker download --tag vla --limit 50   # 按 tag 挑一批先下
./arxiv-tracker download --id 2510.07773        # 只下指定的几篇
./arxiv-tracker download --dir /Volumes/ext/pdf # 放到外部硬盘
```

`pdfs/` 不进版本库（见 [.gitignore](.gitignore)）：几百 MB 的第三方内容，
arXiv 授权你阅读，但没有授权任何人再分发。

规则有测试，全部离线（桩掉 HTTP，不碰 arxiv.org）：

```bash
.venv/bin/python tests/test_download.py   # 选取规则 + 命名 + 续传 + 截断判定 + 限速
```

## 趋势与展望

每个 tag 都能看发展趋势，时间窗可选近一周 / 一月 / 三月 / 半年 / 一年。

**统计口径**：按论文的 arXiv 提交时间分窗；基准日取库里最新一篇的日期，不是今天——这样你某周没读论文不会被算成领域降温。

**看「占比变化」，不要看「篇数增长」。** 你的收藏对近期月份更密集，会把所有基于篇数的增长率一起抬高。占比变化（这个 tag 占窗口内论文的比例，相对前一窗口的变化，单位 pp）去掉了这个影响，所以列表默认按它排序。

潜力方向由三类信号给出，全部可溯源：

1. **尚未充分结合的交叉点** — 两个 tag 各自常见但同时出现的论文明显少于随机预期（lift < 0.45，且随机预期 ≥ 3 篇才报，避免拿噪声说事）。
2. **新出现的说法** — 只在该 tag 最新 1/3 论文里出现、此前从未出现的词组。按比例切分而不是按固定日期，否则大部分 tag 的历史样本只剩五六篇，什么词看起来都"新"。基准不足 8 篇时直接不报，并标明原因。
3. **作者自己说还没解决的问题** — 从近期摘要里抽出含 "remains challenging" / "fails to" / "future work" 等线索的句子。这是最直接的证据，纯抽取，没有任何推测。

```bash
./arxiv-tracker trends --days 90                    # 所有 tag 的总览
./arxiv-tracker trends --tag world-model --days 90  # 单个 tag 的详细信号
./arxiv-tracker trends --tag vla --narrate          # 另外生成文字总结（需要 key）
```

**可选的文字总结**：所有统计都在本地算完，不需要任何 API。如果你想让模型把这些数字写成一段中文总结，设置自己的 key 即可：

```bash
export ANTHROPIC_API_KEY=sk-ant-...
export ARXIV_TRACKER_MODEL=claude-sonnet-5-5   # 可选
```

不设置的话，趋势页上除「文字总结」那一栏之外的内容完全不受影响。prompt 里只喂已经算好的数字，并明确要求不得引入外部论文或编造数据。

## 命令

```bash
./arxiv-tracker run [options]    # 生成本周队列
  --days 7          只要最近 N 天公布的（0 = recent 列表里的全部）
  --top 60          队列里放多少篇
  --cat cs.CV cs.RO 要跟踪的板块
  --max-fetch 500   限制单次 API 查询量（网络慢时用）
  --preview 20      终端里打印前几名

./arxiv-tracker sync              # 吸收 txt 新增 + 合并 papers.jsonl + 打 tag
  --dry-run         只看合并报告，不写任何文件
  --retag           对每篇重跑词表（手改过的依然保留）

./arxiv-tracker tags [--min 5]    # 看 tag 使用情况
./arxiv-tracker tags --explain 2510.07773   # 看某篇为什么得到这些 tag
./arxiv-tracker related <arxiv_id>          # 库里跟它相关的文章（和侧栏同一套信号）
  --limit 25        列几条
  --json            输出完整记录
./arxiv-tracker trends [--tag X] [--days 90] [--narrate]
./arxiv-tracker ui [--port 5173] [--open]   # 三个页面都在这里
./arxiv-tracker stats             # 数据量 + 跨机器同步状态
./arxiv-tracker enrich            # 单独补齐历史论文的英文元数据
./arxiv-tracker export            # 把已接受的论文按原格式追加回 Paper_Reading.txt

./arxiv-tracker download          # 下载收录论文的 PDF 到 pdfs/（可中断续传）
  --limit 20        本次最多下几篇
  --tag vla         只下带某个 tag 的
  --id 2510.07773   只下指定的几篇
  --sleep 15        间隔秒数（默认 15 = arXiv 的 Crawl-delay，调低会警告）
  --dir PATH        换存储目录
  --dry-run         只列出会下哪些 + 预计耗时，不联网
  --status          已下 / 待下 / 下到一半的统计
  --list-stale      列出已下载但已被拒绝/删除的文件（只读，不删）
  --rename          把已有文件改成 <编号>-<标题>.pdf（配 --dry-run 预览）

# 跨机器
./arxiv-tracker incoming          # 看 papers.jsonl 里有什么 + 和本机的差异（只读）
  --limit 50        每节最多列几行（默认 15）
  --json            输出完整报告的 JSON
./arxiv-tracker migrate           # 一次性：从旧的 library.json / labels.json 建库
./arxiv-tracker snapshot          # 只刷新 papers.jsonl，不合并
./arxiv-tracker drop <arxiv_id>   # 删除一篇，并记录可同步的墓碑
  --reason "..."    可选，和墓碑一起留着
```

## 端口被占用

`ui` 默认监听 `127.0.0.1:5173`。如果启动时报 `Address already in use`，通常是上一次的 `ui` 没退干净（关掉终端窗口不一定会杀掉进程）。

先看是谁占着：

```bash
lsof -i :5173                      # macOS / Linux
netstat -ano | findstr :5173       # Windows，最后一列是 PID
```

确认 COMMAND 那列是本项目的 python 之后再杀：

```bash
kill $(lsof -t -i :5173)           # macOS / Linux
taskkill /PID <上面查到的PID> /F   # Windows
```

`kill` 默认发 SIGTERM，Flask 会正常退出；论文库是原子写入的，不会写坏。只有在进程卡住不响应时才需要 `kill -9`。

不想杀进程的话，换个端口也行：

```bash
./arxiv-tracker ui --port 5174 --open
```

## 深色 / 浅色

右上角的 ☀ / ☽ 按钮切换，三个页面都在同一个位置。按钮上显示的是**点下去会变成什么**。

默认跟随系统设置（macOS 的「浅色/深色」、Windows 的「应用模式」）。手动点过之后就固定下来，记在浏览器的 localStorage 里 —— 所以两台机器可以各用各的，不会跟着 `papers.jsonl` 跑。

主题在样式表加载前就定好了，不会出现先闪一下深色再跳成浅色。

配色都在 [tracker/static/app.css](tracker/static/app.css) 顶部的两组 CSS 变量里（`:root` 是深色，`html[data-theme=light]` 是浅色），改那里就行，页面里没有写死的颜色。浅色不是把深色反过来 —— 同一个色相在白底上对比度会不够，所以强调色和三类 tag 的颜色都单独调过，正文、链接、tag 都过 WCAG AA（4.5:1）。

## 快捷键

| 键 | 作用 |
|----|------|
| `j` / `k` | 上下移动 |
| `f` | 感兴趣 |
| `d` | 不感兴趣 |
| `u` | 撤销标注 |
| `o` | 在新标签页打开 arXiv |
| `e` | 展开/收起摘要 |

论文库页面上，`Esc` 关闭相关论文侧栏。

## 数据文件

**跨机器的**（一行一篇论文的 JSONL，可以随时手改）：

- `papers.jsonl`（项目根目录）— **拷这个**。自带渲染和排序需要的一切。
- `data/library.jsonl` — 本机权威状态。**不要手动替换它** —— 本机改动都在这儿，覆盖了就没法合并了。
- `data/synced.jsonl` — 上次合并的快照，三方合并的基准。

**本机的**（不用拷，重建只花时间）：

- `pdfs/` — 下载的 PDF，命名 `<编号>-<标题>.pdf`。`pdfs/.index.json` 记 etag、字节数和文件名，
  只用于展示；**判断有没有下过只看磁盘上有没有这个编号的文件**，所以这个索引丢了也不影响。
- `data/meta_cache.json` — arXiv 元数据缓存（11 MB）。只增不减，所以第二次跑很快。
- `data/candidates.json` — 本周队列 + 完整候选池 id。
- `data/history.json` — 保留给外部工具用的解析结果。
- `data/device.json` — 本机的短 id，仲裁合并冲突时用。
- `data/last-merge.json` — 上次合并的完整报告。
- `data/library.json`、`data/labels.json` — **旧格式，已不再使用**。`migrate` 读完就不管了，留着是为了能随时回退。

### git 里有什么

上面这些**一个都不进版本库**，`.gitignore` 里全排掉了，仓库里只有代码：

| 不提交 | 为什么 |
|---|---|
| `Paper_Reading.txt` | 你自己的阅读记录（群聊导出里有真实姓名）。格式见 `Paper_Reading.example.txt` |
| `papers.jsonl` | 论文库，带你的全部中文备注 |
| `data/` 下全部 | 生成的、本机的，或者就是论文库本身 |
| `pdfs/` 下全部 | 几百 MB 的第三方内容；arXiv 授权阅读，但没授权再分发 |
| `.venv/` | 190 MB 的依赖，`setup.sh` 重建 |

`papers.jsonl` 不进 git 还有一个额外的原因：它本来就是你**手动拷来拷去**的那个文件。交给 git 管的话，等于在三方合并之上又叠了一套同步机制，而且一次 `git checkout` 就可能把你的论文库悄悄退回旧版本。

`data/` 目录本身会保留（靠一个空的 `data/.gitkeep`），因为代码要往里写东西。

每条记录的字段：

| 字段 | 含义 |
|------|------|
| `status` | `saved` 收录 / `rejected` 不感兴趣 / `dropped` 已删除的墓碑（按「已拒绝」处理，见[两台机器之间同步](#两台机器之间同步)） |
| `tags` | 生效的主 tag（≤4）。**要改就改这个。** |
| `tags_auto` | 词表自动算出来的结果，用于检测你是否手改过 |
| `tags_secondary` | 过了分数线但没进前 4 的次要匹配，也参与筛选和趋势统计 |
| `tags_source` | `auto` 或 `manual`。`manual` 的永远不会被覆盖 |
| `note` | 你的中文备注（`dropped` 时存的是删除原因） |
| `updated` / `device` | 哪台机器、什么时候改的。合并时用来仲裁 |

`status` 是关键的一处改动：论文的「决定」和论文本身存在同一条记录里。旧版本把阅读清单放 `library.json`、把 accept/reject 放 `labels.json`，一篇论文有两个家，所以**任何单个文件都没法同步** —— 这就是以前做不了双向同步的根本原因。

`rejected` 的论文也在 `papers.jsonl` 里（680 篇）。不带的话，这边拒过的论文到另一台机器会重新冒出来，而且排序模型会丢掉显式负例 —— 那可是权重 4 倍于普通背景论文的。

`Paper_Reading.txt` 默认**只读**。只有你主动运行 `export`（或点界面上的「导出到 txt」）时才会往末尾追加，格式和你原来的一致，并且是幂等的（同一篇不会追加两次）。它**不跨机器同步**，两台机器各自的 txt 会各自补齐，互不合并。

## 每周自动跑

`run` 和 `sync` 都不会改 `Paper_Reading.txt`，适合挂到定时任务。

**macOS / Linux**，crontab 里加一行，比如每周一早上 8:07：

```
7 8 * * 1 cd /path/to/arxiv-tracker && ./arxiv-tracker run --days 7 && ./arxiv-tracker sync >> data/cron.log 2>&1
```

**Windows**，用任务计划程序（Task Scheduler）建一个基本任务，操作填：

```
程序：   C:\path\to\arxiv tracker\arxiv-tracker.cmd
参数：   run --days 7
起始于： C:\path\to\arxiv tracker
```

命令失败时退出码非 0，所以定时任务能正确报错 —— 不会出现「跑挂了但看起来成功」。

然后你有空的时候再 `./arxiv-tracker ui --open` 确认。

## 注意

- 界面绑定在 `127.0.0.1`，**没有任何认证**。它是单用户本地工具，不要绑到 `0.0.0.0` 或暴露到公网。
- arXiv API 调用之间固定间隔 3 秒（符合 arXiv 的使用规范），所以首次补齐 730 篇历史要半分钟左右，之后走缓存。
- **下载 PDF 是另一套间隔：15 秒**，走的是 `arxiv.org` 而不是 API 主机，规则也不同。见[下载 PDF](#下载-pdf)。
- recent 列表只覆盖最近约 5 个公布日。如果你隔了两周没跑，中间那一周的论文在列表里已经翻页出去了，`--days` 也救不回来——这是 arXiv 列表页本身的限制。

## 依赖

`.venv` 里只有 `scikit-learn` 和 `flask`（其余用标准库）。重建：

```bash
python3 -m venv .venv && .venv/bin/pip install scikit-learn flask
```

## 想进一步提升效果

现在用的是 TF-IDF，词面匹配。换成多语言句向量（比如 `BAAI/bge-m3` 或 `paraphrase-multilingual-MiniLM-L12-v2`）能多抓一些换了说法的论文，代价是要装 `torch`（约 1-2 GB）。接口上只要在 [ranker.py](tracker/ranker.py) 里把 `_vectorizer()` 换成 embedding 编码器，`Ranker` 其余逻辑不用动。

注意 `_vectorizer()` 现在有两个用户：排序和[相关论文侧栏](#按系列读相关论文侧栏)。换了之后两边都会变 —— 这是有意的（「相关」在两处应该是同一个意思），但 [related.py](tracker/related.py) 里的 `TEXT_FULL = 0.25` 是按 TF-IDF 余弦的分布定的（这个库里 top-1 相似度中位数 0.148、p90 0.211），句向量的余弦普遍高得多，要跟着重新标定。
