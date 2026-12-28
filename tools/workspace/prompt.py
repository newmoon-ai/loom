"""Produce a versioned task-specific message without replaying deprecated template text."""
import hashlib
import tomllib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

def digest(data):
    return hashlib.sha256(data).hexdigest()

def scope(stage,role,*,open_design=False):
    if stage.startswith('d'):
        prior_focus = "" if open_design else (
                "优先选择需要读懂现有行为才能处理的需求，例如相互影响的操作或真实消费端的兼容问题。"
                "规模看一个需求贯通了哪些真实调用者、状态、制品或版本。优先让交付结果还要经另一个独立入口使用。")
        shared=("当前只决定这个用户需求能否在指定的真实原料上做成可解、可验的题。"
                "下文涉及实现与评分的检查是供选题参考的风险提示，不是本轮执行清单。"
                "实测能区分主要对错的关键路径，核实离线可行性，把仍需验证的条件留给实施阶段。"
                "不在候选期制作完整判分器、参考解、整套变体或多基座复跑。"
                "若特定编译或对照决定方案能否成立，做必要的小实验，已有同条件证据可引用。"
                + prior_focus +
                "不按改动的文件数、代码量、工具调用次数、试答结果或文档篇幅决定难度。"
                "朴素解法可从题面推断，难度来自处理实际约束。别用隐藏规则、冗长规格或指定写法增加难度。"
                "从小样本开始，按需取值，给循环和线程设上限。读标准输入时接好数据源，否则关闭交互输入。"
                "短探针在容器内限时并设退出宽限，不能只给宿主 docker 命令限时。超时先查进程和输出，勿直接重投。"
                "正常编译和耗时实验留足时间。")
        if role=='author':
            return shared+"把实测与计划分开写。返修先区分本轮必须实测的关键疑点和实施期验收。对变化的关键假设做正反验证，未验项明确留待定稿，不把整套回归提前到每次讨论。有足够依据后提交候选文件和证据，结束本轮。"
        return shared+("独立验证最可能改变结论的假设。按当前轮次核实可行性、区分度和公平性，"
                       "退回时分开写本轮必须实测的关键疑点和实施期验收。说明什么结果会改变可行性结论，不能以耗时为由忽略重大错误。不要要求作者提前完成实现或替作者再做整套验收。")
    return ("现在进入实施与验题，完成实际可运行的题包。本轮保留完整验收。"
            "下文各场景供按题选用。先看当前阶段还缺哪项决定性证据，不逐段生成自测清单。"
            "从使用者的角度把同一规则在题面、公开协议和示例中的表述放在一起核对。"
            "遇到条件重叠时看两种自然解读是否都会被正确对待。"
            "对会写文件或将输出再次作为输入的功能，核对失败后的文件状态和往返后的实际含义。"
            "把这些对照留在内部记录，不向作答者列出测试。")


def design_version(line):
    marker = line/'in/design-pass'
    return marker.read_text().strip() if marker.is_file() else ''


# Only the private candidate pair gets the cohort-level aim. Neither the
# instruction, the verifier nor the decision to accept an answer uses it.
AIM = ("给前沿编程智能体设计值得深入研究的工程任务。以一批独立首答的满分率低于 50% 为目标，"
       "高于 60% 就回看选题。即使做对，也希望有 20 到 30 分钟甚至更长的实质调查、实现和验证。"
       "这是批次目标。候选阶段不调用答题模型，不估报成绩。不得据此给单题打分或退修。")


def explore(stage, role):
    if stage == 'd1':
        if role == 'author':
            return AIM + (
                "从本仓用户真正想完成的工作出发，工种只定交付方向。你可以换切口、扩大范围或跨越模块，"
                "不必套用示例。想象一位熟悉通用库的开发者只读工单和新增说明，能否一次写完并验证。"
                "陌生的题材也可能有现成解法。若主要工作已被说明书或一个调用替他做完，再查真实使用方式，"
                "选择更值得投入的需求。把你发现的工程难点和公开依据写在候选里，给用户的工单只说必要事实。")
        return AIM + (
            "先独立研究公开起点，试着从熟悉这类项目的开发者视角找到最省事的正确做法。"
            "若脱离本仓也能按说明直接交差，指出决定难度的那项工作为何消失，"
            "给出你在实际工程中找到的更有价值的方向。程序重建和独立建仓可从可观察语义或兼容需求判断。"
            "不要禁用合理捷径。按实判决，首轮可行也会有第二轮推敲。")
    if stage == 'd2':
        if role == 'author':
            return AIM + (
                "结合独立评审提供的最简做法，再研究自己最不确定的地方，必要时改变原来的目标。"
                "若仍需深入工作，就把范围收稳。让关键选择能由用户请求、公开工程或可观察行为推断。"
                "不能推断的业务取舍由用户说清。保留实测和取舍，题面不写实现路线、测试名或逐项验收表。")
        return AIM + (
            "重新看用户能见到的材料，判断哪些困难需要探索，哪些只是缺信息。"
            "核对作者对最简做法的判断，尝试另一条合理路线。能够区分主要对错就收敛。"
            "不强求第二种故障、固定交接流程或额外功能，不用删除必要信息来制造难题。")
    if stage.startswith('d'):
        return "只追查影响可解性或公平性的争议。允许调整需求，不按轮次加功能。"
    return ("用已有判据验证真实用户结果。等价实现都应通过，忽略核心需求不能满分。"
            "先排查环境和判据误差，再归因给答题者。快速解出也照实记分，不得事后针对这份解法设卡。")


def working_rules(line):
    text = (HERE/'design.md').read_text()
    if design_version(line) != 'interaction-v2':
        return text
    # Replace the v1 selection recipe, retaining every shared acceptance rule.
    before, sep, rest = text.partition('## 候选如何选得更有区分度')
    _, end, common = rest.partition('## 评审分级')
    if not sep or not end:
        raise ValueError('missing candidate or review section in design.md')
    return before + end + common


def lane_scope(line, description):
    if design_version(line) == 'interaction-v2':
        return description.partition('\n选题时可以这样深化。')[0]
    return description


def direction(line, stage, key, role='author'):
    """Offer one reproducible exploration and its alternatives, scoped to this lane."""
    if stage not in ('d1','d2'):
        return ''
    version = design_version(line)
    if version == 'interaction-v2':
        # On average, half the authors explore without an example. Others get
        # one optional idea, once. No shared hint biases the first reviewer.
        if role != 'author' or stage != 'd1':
            return ''
        seed = int(digest(('explore/'+key+'/'+line.name).encode())[:16], 16)
        if seed % 2 == 0:
            return ''
        choices = json.loads((HERE/'directions.json').read_text())[key]
        hint = choices[(seed // 2) % len(choices)]['example']
        return "先按你的判断探索。若一时没有方向，可以想想这个例子，完全可以另选。"+hint
    if version != 'interaction-v1':
        return ''
    choices = json.loads((HERE/'directions.json').read_text())[key]
    # Stable across author, reviewer, retry and d2. New variants have their own line ID.
    index = int(digest((key+'/'+line.name).encode())[:16], 16) % len(choices)
    focus = choices[index]
    others = '、'.join(row['name'] for i,row in enumerate(choices) if i!=index)
    return (f"本线可探索「{focus['name']}」（{focus['id']}）。{focus['example']}"
            f"也可从{others}或本仓其他真实使用方式取材。"
            "这是取材建议，不是额外的必做功能。只选一个连贯需求，沿现有调用方追到交付结果。"
            "先核实已有接口能推出什么。题面只补使用者必须决定、从代码与公开资料推不出来的条件。"
            "第二轮沿用已经选定的需求，若首轮另选方向不必切回。")


# Reviewer prompts only. Keep the public request and scoring policy independent.
CONSUMER_CHECKS = {
    '01-bugfix': '修好直观症状后，让同一位用户重试或继续使用已有对象，核对既有状态和正常路径。',
    '02-feature': '在同一个会话中让不同调用方交替使用新功能，比较数据、预算或错误实际归谁。',
    '03-terminal': '只带走约定交接的产物，到没有现场残留的接收端使用，再抽一段历史核对能否复原。',
    '04-program-rebuild': '从公开用法挑两种本来独立的操作，把它们连起来，用原程序确定交给下一步的真实结果。',
    '05-spec-to-repo': '挑一份已有生产者写出的合法数据，交给新实现，再用独立消费者读取。检查协议允许的不同表示。',
    '06-refactor': '让另一个公开入口使用同一抽象，核对替换时的不变量，允许不同的合法组织方式。',
    '07-migration': '让新实现接手旧版本的真实产物或未完工作。既要核对写出的内容，也要核对旧数据读回后的业务值。若是运行时迁移，换一个宿主状态完成或重试原操作。',
    '08-ci-gates': '分别改变无关展示和会影响接收者的一项事实，比较实际放行的版本和制品，避免两种变化互相遮蔽。',
    '09-test-eng': '将两个本来分开验证的操作放进同一段使用历史。比较一次真实回归和只改变呈现的等价行为。',
    '10-env-build': '拿搬走的包在干净位置运行下游客户端，再试更新失败后使用前一份产物。不能只看编译退出码。',
}


def consumer_check(line, stage, role, key):
    """Offer one lane-specific counterexample before initial approval, without a new gate."""
    if role != 'reviewer' or stage != 'i1':
        return ''
    version = design_version(line)
    if version == 'interaction-v2':
        return ("初审先独立推断用户看到的结果，再读私测和参考解。"
                "从公开契约、原程序或真实使用方取得独立依据，避免两套解法重复同一个误解。"
                "验证过于依赖某种写法的判据，尤其留意配置拼写和等价表示。"
                "只在现有 findings 中写结论，非核心边界记建议。")
    if version != 'interaction-v1':
        return ''
    return ('初审内部对照。读完公开起点，先给自己的样例写下预期，再读作者的私测和参考解。'
            '可沿这个方向选一个真实场景，按本题取舍。'+CONSUMER_CHECKS[key]+
            '用独立的公开依据核实参考解也做对，别只看它通过自己那套测试。'
            '如果两份解法沿用了同一段关键逻辑，不能用它们相互证明。优先从旧程序、接收方或公开约定独立取值。'
            '只有实现不同而用户结果等价就放行。角色或版本的取舍确实有歧义时，只补决定结果的那句话。'
            '结论写进已有的 findings，不另加审批、作答或额外轮次。')


def design_pass(line, stage, role):
    """The extra pass is pinned on new P19 lines. Never reopen an old task."""
    version = design_version(line)
    if version == 'interaction-v2':
        return explore(stage, role)
    if version != 'interaction-v1':
        return ''
    if stage == 'd1':
        if role == 'author':
            return ("首轮选题。基于本仓实际调用方，比较一个直观的小改动和一个需要贯通多个行为的需求。"
                    "优先在原生项目里找能直接运行的调用者和会接手结果的下一环。说明用户为何会这样用。用一次短实验演示普通流程能完成、换一个条件后却交付错误的同一个朴素方案。"
                    "把公开依据、输入变化和实测差异记进 CANDIDATE.md。若旧设计只能靠猜测、抄文件或按清单实现，换一个更有价值的场景。")
        return ("首轮评审。先按用户请求设想最省事的可交付方案，再查起点。若方案本来就正确，不要强造反例。先试题面加常识就能写出的办法，再找一个只有读过现有行为才能处理的真实操作，"
                "在 findings 里给出公开依据与观察结果，把下一轮最值得改变的条件写进 request。"
                "可行时照实判 CONVERGED，调度器仍会发 d2。已有 REVISE 直接用返修轮完成同一工作。")
    if stage == 'd2':
        if role == 'author':
            return ("第二轮选题。复用首轮可行性证据，在同一条业务路径上改变一个此前没验证的条件，"
                    "实测评审提出的简便做法。假设已经修掉首轮问题，继续把结果送给真正的下一位使用者，检验首次成功以后还会不会出错。换一个调用者、数据结构或历史，别只换数字。若简便做法已满足需求就接受它，必要时改选更有深度的需求。"
                    "把已经单独跑通的两种用法放到同一次交接里，找出它们如何互相影响。若用户只会单独使用，就换更贴近现场的情形。"
                    "记录保留或重写的理由、简便做法失效的位置及仍然合法的另一种解法。最后只保留一份连贯的用户请求。")
        return ("第二轮评审。先只读公开材料，写下你认为正确的结果，再对照作者结论。用不同的输入组合核实一次，"
                "尝试只靠题面和新增说明直接解题。若照着说明就能交差，找出需要读现有代码或观察程序才能判断的关键结果。若找不到，改选同类高价值需求，勿仅删掉必要条件。确认普通做法确有业务损失，另一种合规实现不会被误扣。区分度有证据且无重大问题即可收敛。"
                "区分需要自行推断的工程行为与必须由用户选择的业务规则。不要靠罗列特例或让人猜业务取舍加难。若需继续返修，只列能改变判决的具体差异。")
    if stage.startswith('d'):
        return "后续候选只复查有争议的行为与受影响的公开依据。不要反复扩充范围或拿同一结论换一批例子。"
    return ("实施时复用候选阶段最有信息量的对照。冻结前让同一份判据实际区分参考解、普通场景可用的缺陷解和另一种合法做法。"
            "缺陷解应能通过主要用法，漏掉的是会让用户结果出错的关键交互。对照放在私有目录，在原有 alignment 或 findings 中记录运行结果。答题者无需提交这些材料。"
            "结果出乎预期时先查条件、环境和判据。模型一次做对照常记分，封存后不得专门针对它的写法补卡点。")


def revision_focus(role):
    """Prioritize actual changes without making old private probes a release gate."""
    action = ("先复现本次退修指出的误判，再改掉共同成因。把受影响的私有样例按行为分组，"
              "优先用能区分修复前后的正反例。若又有不同故障机制，再补对应对照。"
              if role == 'author' else
              "独立核对本轮修复和最可能受影响的相邻行为。退修一次列清可复现的重大问题及其公开依据，"
              "不把上轮私有样例数量或整套复跑当作许可条件。检查同类误判是否已改掉共同成因。")
    return ("返修先看上次判决。" + action +
            "例如只改参数处理，先看原错例和仍应通过的合法调用。共享判据变动就覆盖实际受影响的不同路径。"
            "历史对照留档备查，不随每个新版累加整批重跑。旧记录不能当作新版实测。"
            "已解决且无新阻断就按当前阶段推进。最终版本的正式对照、一次真实作答、同答复判与独立双签照常执行。")


def contrast_focus(stage,role):
    if not stage.startswith('i'):return ''
    first=('初审先从题面和公开材料独立选出最可能改变结论的行为，写下预期，再核对作者的解释。'
           '优先选作者未用的普通场景，若已看过答案，另找一条独立证据。'
           if role=='reviewer' else
           '封存前从题面和公开材料独立推断关键结果，避免参考解、判据和示例共用一个假设。')
    return (first+'真实作答前，围绕这个行为比较合法的不同实现和只缺核心步骤的版本。'
            '固定其他条件，记录公开依据、实际业务结果和判分差异。已有可靠证据可复用，按风险选择对照，不凑次数。'
            '初审授权前可给 p19 check-workspace 或 compare-examples 加 --expect full 或 --expect loss，'
            '分别检查合规样例是否被误扣、缺少关键能力是否仍得满分。成对比较时以全过的样例为基准。'
            '核实参考解在真实调用方的表现。按公开承诺选择不同工作目录、编码、超时或线程上下文，核对结果和失败后的状态。'
            '若判据跟踪调用，用同一对象的合法别名作对照。没有观察到调用时先核对跟踪方法。'
            '用独立调用方直接验证公开入口。检查等价的调用方式、标识复用和取消后的状态，避免只在适配器内成立。'
            '后续判分还依赖的程序、输入和父目录应当始终由判分方控制。按答卷用户的实际权限核对，另给可写输出目录。'
            '核对答卷文件时只扫描交卷目录和本次创建的私有副本。共享临时目录可能含无关套接字或挂载，勿遍历或批量清理。交卷目录内的文件类型和越界检查照常执行。'
            '诊断命令若可能等待读入，显式提供输入或关闭标准输入，限定诊断时间。正式验题用原有时限，勿重复发起。'
            '若此前参考解确有错误，还应检查原错例在新版判据上的得分。'
            '已授权或已作答的归档只复核记录。私有样例不代替签署，不向题面附加检查点。')


def build_review_focus(stage,key):
    """Private controls for grading source builds. Do not copy into the request."""
    if not stage.startswith('i'):return ''
    if key=='04-program-rebuild':
        return ('复核新副本内的编译结果。收件规则针对提交树。编译后入口可用树内相对链接指向本次自产程序，'
                '确认解析后仍在隔离副本内，拒绝断链、循环和越界，运行时保持观察器不可用。'
                '实际比较直接生成和树内链接。以编译和实际行为为准，允许显式指定语言的自定义后缀。'
                '若要求直接执行 ./compile.sh，核实权限并让系统按脚本首行选择解释器。'
                '对照时可以复用同一份程序，只变更入口指向，比较直接运行结果和最终得分。')
    if key in ('01-bugfix','02-feature','05-spec-to-repo','06-refactor','07-migration','10-env-build'):
        return ('若编译答卷，使用干净副本从源码重建。留着一次成功的中间文件和可执行程序，只破坏必需源码，'
                '核实旧产物不能维持满分。也要验证保留缓存的正确源码可用。'
                '依照公开的构建和消费方式判断，用有效的替代布局或构建变量检查误扣，避免写死目录名或源文件的拼法。')
    return ''


def reviewed_language(line):
    """Only use reviewed metadata bound to this task for private reminders."""
    path=line/'in/dataset-review.json'
    try:
        if path.resolve()!=path or not path.is_file() or path.stat().st_size>131072:return ''
        record=json.loads(path.read_bytes())
        if not isinstance(record,dict) or record.get('task')!=line.name:return ''
        language=record.get('upstream_language')
    except (OSError,ValueError,RuntimeError,RecursionError):return ''
    return language if isinstance(language,str) else ''


def candidate_focus(line,stage,role):
    """Point to the native runtime before the task language has been chosen."""
    if not stage.startswith('d'):return ''
    language=reviewed_language(line)
    runtime={'java':'JDK','php':'PHP CLI','javascript':'Node.js','csharp':'.NET SDK'}.get(language)
    if not runtime:return ''
    action=('优先设计沿原语言真实入口解决的需求。' if role=='author' else
            '独立核实候选所需的离线能力，别因只看到底层镜像而建议改写。')
    return (f'本题原料语言为 {language}。toolchain="{language}" 提供 {runtime}。'+action+
            '这是选题建议，不限定合格答卷的写法。')


def local_build_focus(line,stage):
    """Choose one internal implementation reminder from the reviewed intake."""
    if not stage.startswith('i'):return ''
    language=reviewed_language(line)
    if language in ('c','cpp'):
        return ('站内复核。若提供构建或测试脚本，请在已有自测中按公开用法运行后检查交卷目录。'
                '收件只接受普通文件和目录。Libtool 等会在 .libs 生成链接，请让脚本把构建和安装产物放在工作区外的独立临时目录，'
                '必要时复制源码再构建，保留答题改动。不要要求作答者手工清理，也不要把站内规则写进题面。')
    if language=='ruby':
        return ('站内复核。若构建通过 Git 枚举文件，另在不含 .git 的提交副本验证安装内容。'
                '首次运行和复判应使用相同的受控文件清单，确认加载的是本次产物。不要给提交补隐藏索引。')
    if language=='rust' and line.name.startswith(('p19-02-','p19-05-','p19-07-','p19-10-')):
        return ('站内复核。若题目承诺 Cargo 下游按包名使用库，在干净目录用普通路径依赖验证。'
                '区分包名、库名和导入别名，对照默认库与显式 crate-type = ["rlib"] 的等效用法。'
                '若只交源码，可在环境里把 CARGO_TARGET_DIR 放到工作区外的独立可写目录，避免携带构建缓存。必交产物保持原位。')
    if language=='python':
        return ('站内复核。判据导入提交时保持源码树不变，使用 Python -I 时请同时加 -B 或在副本测试。'
                '若需归属测试失败，请核对真实用例来源，避免只认输出文字。')
    return ''


def disconnect_hint(line, role, source, n):
    """Offer one static note for two consecutive failed writes of the same dispatch.

    This does not classify tool outcomes or authorize a retry. The role and the
    scheduler still use their original receipts, eligibility rules and limits.
    """
    if role!='author' or n<3 or not re.fullmatch(r'[di][1-9]\d*\.txt',source.name):
        return ''

    def bounded(path, limit, tail=False):
        if path.resolve()!=path or not path.is_file() or path.stat().st_nlink!=1:
            raise ValueError('unexpected history file')
        with path.open('rb') as f:
            if tail:
                size=f.seek(0,2)
                f.seek(max(0,size-limit-1))
            data=f.read(limit+1)
        if tail and data.endswith(b'\n'):
            data=data[:-1].rsplit(b'\n',1)[-1]
        elif tail or len(data)>limit:
            raise ValueError('unfinished or oversized history entry')
        return data

    try:
        for i in (n-1,n-2):
            base=line/'rounds'/f'author-r{i}'
            meta=bounded(base.with_suffix('.meta'),16384).decode().rstrip('\n')
            if not meta.startswith(f'role=author round={i} rc=1 '):
                return ''
            msg=line/'in'/f'with-inbox-author-r{i}.txt'
            sid=bounded(line/'session.author',512).decode().strip()
            if (not sid or (' session='+sid+' ') not in meta or '\n' in meta
                    or not meta.endswith(' prompt='+str(msg))):
                return ''
            end=json.loads(bounded(base.with_suffix('.jsonl'),65536,tail=True))
            if (not isinstance(end,dict) or end.get('type')!='result' or end.get('session_id')!=sid
                    or end.get('is_error') is not True or end.get('subtype')!='success'
                    or end.get('terminal_reason')!='api_error'
                    or end.get('result')!='API Error: Connection lost mid-response. The response above may be incomplete.'):
                return ''
            record=json.loads(bounded(msg.with_suffix('.binding.json'),4096))
            snap=msg.with_suffix('.source')
            if (not isinstance(record,dict) or record.get('role')!=role or record.get('round')!=i
                    or record.get('original')!=source.name or record.get('source')!=snap.name
                    or record.get('original_sha256')!=digest(bounded(source,1048576))
                    or record['original_sha256']!=digest(bounded(snap,1048576))
                    or record.get('prompt_sha256')!=digest(bounded(msg,1048576))):
                return ''
    except (OSError,ValueError,RuntimeError,RecursionError):
        return ''
    return ('仅用于恢复，不写入题面。当前阶段连续两轮回复中途断流。先核对已有草稿、命令结果、'
            '评审意见和提交回执，沿用已确认的工作。遇到状态未明的操作先核实，不重放。'
            '下一步只处理一项待办。长草稿每次只改一个字段组或一个函数，先读回确认。'
            '不拆分正式判决或签名，不改动历史，保留完整验收。')


def compose(line, role, source, n):
    def read(rel):
        p = line / rel
        return p.read_text() if p.is_file() else ""
    stage = source.stem.split("-")[-1]
    if not re.fullmatch(r"[di][1-9]\d*", stage) or source.parent != line/"in":
        raise ValueError("unexpected dispatch stage")
    info = json.loads(read("intake.json"))
    k = int(stage[1:])
    repo = info["repo"]
    prior = stage[0] + str(k-1)
    msg = [f"# P19 工作区合成 | {line.name} | {info['pipeline']} | {stage} | {role}",
           """站内工具入口，仅供出题与评审。$CODE 是当前核心目录，候选检查器与最终题包工具分开放置。
本轮交给外层调度器收尾。请勿手动执行 workspace_coordinator、finish_impl 或 settle_verdict，也不要改写阶段状态、快照和授权记录。
候选检查器在 "$CODE/tools/check_candidate.py"。作者运行 "$LOOM_PY" -IB "$CODE/tools/check_candidate.py" "$LINE_DIR/work/out/candidate.json" --quality "$ADAPTER/quality.toml"。评审检查当前 snap 下的同名副本。
题包工具在 "$LOOM_CORE/../tools/p19_author.py"，模板在 "$LOOM_CORE/../tools/workspace/template/"。实施阶段按角色权限调用，候选阶段无需制作交付包。
宿主用 probe=$(mktemp -d "$TMPDIR/probe.XXXXXXXX")，容器内路径仅在容器内使用。不要直接写宿主 /tmp，证据保存在本角色目录。p19 run 和 resume-controls 要用站点原始 TMPDIR，不要将 probe 导出为 TMPDIR。宿主路径不会自动映射到容器。请核对夹具路径、属主和读取权限，不要更改宿主私有目录权限。
宿主机多人共用。只清理自己创建且已核实的单个子进程。禁止按账号、用户名或进程名批量终止进程。判题器的超时清理只在本题隔离容器内复现。
只查环境是否就绪请用 "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" env-status。它仅显示固定工作变量是否已设置。不可列出整份环境再筛选，工具回显会保存在原始记录中。不要打印认证值。""",
           design_pass(line,stage,role),direction(line,stage,info['pipeline'],role),
           consumer_check(line,stage,role,info['pipeline']),
           scope(stage,role,open_design=design_version(line)=="interaction-v2"),contrast_focus(stage,role),read(f"in/INBOX-{role}.md"),
           candidate_focus(line,stage,role),working_rules(line),
           f"""本题根目录 $LINE_DIR={line}。作者目录 work/，独立评审目录 review/，只能写入本角色目录。
仓库 {repo}，起始 Git {info['commit']}，超级 Docker {info.get('upstream_version','')} {info['config_digest']}。
请先读 $LINE_DIR/intake.json 和 $LOOM_ROOT/superset/{repo}/HANDBOOK.md。身份以这些文件为准。不要读其他题或者在本题之外写文件。首次使用实际镜像、核实真实行为。Docker 用 --rm --pull=never --network none --cpus 2 --memory 4g --pids-limit 512，按手册确定工作目录、非 root 身份和缓存。做好工作目录属主预检，保存真实退出码。不得修改共享标签，不要执行旧交付脚本。宿主探针只用本题新建的目录或隔离容器，临时文件用 mktemp 或 tempfile 建在 TMPDIR 内。只调整自己新建的子目录，保留 TMPDIR 本身的权限，不扫描父目录。先校验参数，再枚举输入。自测命令设合理超时，检查每个测试臂的真实退出码和日志。使用 docker exec 时 -u、-e 放在容器名之前。工具运行中不要重复发起。""",
           read("DESIGN-SCOPE.md")]
    if role in ("author","reviewer"):
        msg.append("以下操作提示不写入题面。若一次小检查就能决定下一步，先看实测结果再选方案。"
                   "长代码只在本角色可编辑的草稿中按功能分段写入，继续前先核对落盘内容。"
                   "判决、签名等一次性提交仍按规定完整写入，回执不明时先查原记录，勿重复提交。")
    catalog=json.loads((HERE/'lanes.json').read_text())
    key=info['pipeline']
    msg.append("共享主机只查本题。空间用 df -P .，不要运行 docker system df、全机 docker stats、全局容器或卷枚举，也不要逐个遍历 inspect。"
               "只按本题已有的容器 ID、确切名称或专属标签查询，诊断单次限时 20 秒。"
               "已有 reward 而外层未结束时，先查本题前台进程和记录。若在清理容器，保留原进程，不另起一份。"
               "如果无目标的查询被拒绝，请改用本题记录，不要用绝对路径、别名或改 PATH 重试。"
               "双向管道要同时发送和读取。可用 communicate 配合超时，连续流则并发排空输出，别等写完才读。"
               "只有显式管道、输入重定向或 heredoc 才给 docker run 加 -i。没有输入时去掉 -i，"
               "避免 cat、python - 或 sha256sum 等待空闲的工具输入。对可能阻塞的临时探针，在容器内给探针本身设超时。"
               "等已有作业先核对进程与回执。用 p19 capacity 查当前构建策略，退出码 75 不是百分比。"
               "以当前 available 为准，别从历史日志或 df 推算门槛。不要派后台脚本、长 sleep 或循环轮询容量。"
               "仅在明确未封版、已无在途操作、准入恢复后重试原版 prepare。"
               "这些是站内操作建议，不写入题面和交付说明。")
    if stage.startswith('i'):
        msg.append("站内长操作请用独立前台 Bash 调用，省略工具的 timeout 参数，沿用站点预算。"
                   "check-workspace、compare-examples、self-check、prepare 和 run 都可能在启动容器、"
                   "复制或收尾上花较长时间。不要套短 timeout 或把多次调用串在同一个限时命令里。"
                   "命令被中断时先查看本题的 docker.steps.jsonl、进程和回执，结果未知不得重启。"
                   "短探针仍单独限时。这些说明仅供站内操作。")
    focus=local_build_focus(line,stage)
    if focus:msg.append(focus)
    if info.get('upstream_version')=='V224':
        msg.append("V224 仅供取材。先区分离线准备失败、原测试失败与工具读不出结果。"
                   "pytest 安静输出时，若包装器显示 format none 或零项，保留原始退出状态。"
                   "如需复核，在隔离副本按原命令另存 JUnit XML，逐项对照通过、失败、跳过和预期失败。"
                   "详细输出也可能合并名称。原测试数不作选题门槛，任务要自行设计并实跑独立检查。")
    if key not in catalog:raise ValueError('unknown category')
    kind='ratio' if key in ('04-program-rebuild','05-spec-to-repo') else 'binary'
    msg+=[(HERE/'brief.md').read_text(), '本线任务类型 '+catalog[key][0]+'。'+lane_scope(line,catalog[key][1])]
    if key=='04-program-rebuild':
        msg.append((HERE/'observer.md').read_text())
    if key=="10-env-build":
        msg.append("先确定交付的是源码还是构建产物。工作区收件只支持普通文件和目录。动态库链接与虚拟环境可以在工作区外试装。"
                   "仅交源码时，确需保留临时输出，可在冻结前用 task.toml 的 artifacts 排除起点不存在、从源码完整重建的顶层临时目录。"
                   '可选 exclude=[".git","./build","./bundle"]，按此顺序仅列所需目录。须向用户说明这些目录不交付。'
                   "需要交付的产物、现有文件和源码不得排除。首次判分仍能看到构建留下的临时目录，复判只收到收卷清单中的文件。"
                   "按公开步骤实际构建一次，保留和省去这些临时目录时逐项对照。预置产物检查也要按收卷范围判断，别误扣正常构建。")
    msg.append("计分信息只供作者和评审使用。不要写进给用户的请求，不需要为每项判据额外写一句题面。")
    if stage.startswith("i"):
        msg.append("判题时让普通程序只看到业务所需的文件名与参数。检查重定向的标准输出和错误文件也未泄露样本名或预期结果。用中性标记按真实进程身份核实私有判据及副本的读写权限。首次执行提交代码前就要隔离，包括 Go 测试的 init 和 Rust 的构建脚本。只读仍可泄露，别让程序读到后续断言源码或预期。把透露预期的文件名或目录名换成中性值复测，不能影响业务结果。")
    if key in ("06-refactor","07-migration"):
        if key=="06-refactor":
            msg.append("若要求真实委托，先从旧调用方核对结果与状态。在独立副本中局部改变目标组件的可观察行为，"
                       "再验证变化是否传到业务入口。允许间接调用，单看字段或语句是否存在无法证明结果来源。"
                       "扰动时保留提交的其他接口。对照业务调用方还使用新增接口的合法解与只调用无关辅助步骤的缺陷解。"
                       "若只有替换组件后编译失败，先核对探针兼容性，修复探针再验，不能据此给原解扣分或放行。")
        else:
            msg.append("检查本次实际编译或加载的输入和产物。用正常注释及合法语法核对误扣，"
                       "不要把提到旧依赖的文本和实际消费旧组件等同。")
        if stage.startswith("d") and k>=3:
            msg.append("多轮在同一内部约束上反复误扣或漏判时，找出约束服务的用户需求，"
                       "把它改写为可独立观察的边界。保留核心要求和已验证的反例，"
                       "本轮优先复核有变化的证据和仍有分歧的行为。实施阶段按最终版本完整验题。")
    if key=="07-migration":
        msg.append("先确定哪种正常业务输入真正需要迁移后的能力。小输入或常用路径可能合理地不经过新接口。"
                   "没有公开依据，不要求每次调用都经过相同内部路径。对照同一依赖的另一层真实入口，替身未接管不能直接判错。")
        msg.append("在内部根据实际依赖边界、加载来源和消费行为判断迁移。旧版防回退检查、注释和回归夹具可以保留历史版本信息。"
                   "不要仅凭片段匹配认定旧库仍在，也不要据此从测试副本移除业务文件。")
        if stage.startswith("i"):
            msg.append("用同一组能触发迁移需求的输入验证依赖、实际输出和移除旧实现后的行为。"
                       "与只在需要时调用新库的合规实现对照，另确认真正漏迁移会被识别。若明确要求删除旧副本，先核对实际提交，再处理测试副本。"
                       "启动成功、导入成功或单个短样例不足以证明依赖是否有效。")
            msg.append("若公开要求迁移具体处理步骤，固定启动和配置，改变业务数据，核对业务环节实际取用的结果。"
                       "以仅在初始化或旁路使用新依赖的版本作反例，并允许与迁移目标无关的步骤采用其他实现。")
            msg.append("有多个明确指定的业务环节时，分别跟踪一次真实请求。保留新依赖的真实入口，只绕开其中一个必需环节，确认能发现差别。")
            msg.append("公开名字逐一从下游导入。若只要求旧测试仍通过，保留原测试后追加一条有效测试应可接受。")
            msg.append("若对象能在创建后配置，按处理数据时的真实状态判断，核实延迟配置和只初始化未使用两种情况。")
            msg.append("用同一公开输入核对迁移前后的默认行为。原库和目标库有分隔、格式或编码差异时，以用户约定为准。")
            msg.append("遇到宏或包装层时，核对实际注册、调用和运行结果，用等价别名做对照，不能只认单一拼写。依赖改名后仍按包标识和实际消费判定。")
            msg.append("如有残留扫描，在合格实现中保留旧版防回退检查作对照，再确认真正使用旧库的版本不能通过。"
                       "有暂存或快路径时，对照不同合理容量，分开核实业务结果和依赖实际使用。"
                       "仅把一条输入改得刚好越过旧上限，无法证明其他合法实现都应在这里使用新库。")
    if stage.startswith("i") and key in ("03-terminal","05-spec-to-repo"):
        if key=="03-terminal":
            msg.append("若规则约束整份发布物，从实际归档反查直接复制和生成的文件，检查各条发布路径与失败后的旧版本。")
            msg.append("如果允许另选输入根目录，用只含必要输入的新目录单独运行，分清固定资源和随任务迁移的数据。")
        else:
            msg.append("对比公开操作的组合顺序和中间状态。把初始状态换为空，或颠倒声明顺序，核实参考解与独立消费者一致。若提供默认配置，直接用库的默认值，在同一进程重复调用。")
        msg.append("若输出位置可选，核实与输入重叠、重复写入或写入失败时的实际结果。检查原始数据、旧产物、临时文件与退出状态，遵循公开承诺。")
        msg.append("如果判分需要适配层，让独立调用方直接使用提交的公开入口，避免适配层代做默认行为。核实缺少入口或默认值错误时确实会失败。")
        msg.append("若一个步骤消费另一步骤的产物，实测让参考解读回自己的输出。区分排序前后的字段，换一批合法名字并打乱创建顺序。")
        msg.append("把‘必须有’和‘可以没有’逐对象核对。若规则约束最终产物，让独立使用者从成品读取，"
                   "覆盖不经过常用辅助函数生成的内容。若同一结果可由不同入口产生，"
                   "分别核对最终结果、错误返回和失败后已有文件。")
    if stage.startswith("i") and key in ("08-ci-gates","09-test-eng","10-env-build"):
        msg.append("核对真实用例身份和执行状态。若未限定报告格式，比较等价报告与执行时附注，分清允许的附加跳过、必需项未执行和真实失败。")
    if key=="10-env-build":
        msg.append("内部核实新产物来自本次构建，要求运行的测试确实执行。优先从下游实际使用判断，不能只信成功文字或旧产物。"
                   "涉及编译选项时复核同义参数的分写、合写和其他公开允许的形式，以实际取用的头文件、库或模块为准。")
        if stage.startswith("d"):
            msg.append("候选期先选最小的差分对照验证可行性，保留同版本证据，避免为每处小改重复运行整套长测试。")
        else:
            msg.append("从本次构建的记录定位产物，允许公开范围内的替代布局和内部名称，如 Cargo 显式指定本机目标。从清单读取入口，别用原文件名识别真实测试。")
            msg.append("若交付 Python 安装包，试读发行元数据和文件清单。隔离源码后从已安装的副本作实际消费，允许合法字段留空。")
            msg.append("逐一在隔离副本中使用必交产物。若同时要求静态和动态库，分开链接运行，确认损坏其中一种时另一种不能代替它。")
            msg.append("实施和初审在干净副本完整复验。对照一个合规替代和一个未实际构建或跳过必要测试的变体，记录真实得分。")
            msg.append("先按普通用户的默认命令实际交付。不要让探针指定的构建位置、缓存或输出详细度替提交修好配置。"
                       "再换一个合法输出目录或安静模式，核实实际产物及必要测试执行情况。不同构建要隔离旧缓存，切勿直接清理提交指定的路径。")
    if key in ("08-ci-gates","09-test-eng"):
        msg.append("内部复核只从公开行为推出结论。将影响合法使用的启动位置、可写范围和收集方式写在相应公开入口。"
                   "不要用隐藏用例、判分流程或测试清单扩充题面。清单参数允许不同位置时，分开当前目录和清单所在目录验证相对路径。")
        if stage.startswith("i"):
            msg.append("签署前从已有自测核对整套冷构建耗时。每例单独跑得完，也可能合计超时。精简重复编译时保留必要的正反对照，不跨场景复用答题者可改的缓存。")
            msg.append("若要核对结构化输出，按约定的记录边界完整解析。核实多余内容和等价表示分别得到应有结果，区分数值与文本。")
            msg.append("并列操作和多输入的承诺要分开核实。分别保留其余操作和首个输入的正确结果，核实单独漏掉另一项会不会仍获满分。")
        msg.append("以实际被测进程的身份检查程序名、目录参数、工作目录、环境和审计日志路径。都不能透露隐藏样本身份、故障或预期结果。"
                   "用无关的随机路径，报告名也不要沿用按预期分组的固定序号。只在判分程序内对账，保留业务必需的公开路径和文件名。")
        if stage.startswith("i") and key=="09-test-eng":
            msg.append("每次回放重新分配可写目录，包括 HOME、TMPDIR 与工具缓存。交错安排正常实现和缺陷实现。"
                       "让只记调用次数、不碰业务的测试走同样流程，不能拿满分。变换顺序后正常答卷的分数应相同。")
            msg.append("若要求双向转换，单独去掉一个方向再测。若要求精确比较，确认只比一部分的测试不能靠其他断言得满分。")
        if key=="08-ci-gates":
            msg.append("按公开要求区分静态规则和必须运行的行为。需要运行时，独立确认每项关键行为确实发生，"
                       "不能只看候选源码特征、成功文字或自报结果。允许其他合规的执行方式。")
            if stage.startswith("i"):
                msg.append("分别让一项关键行为出错，其他行为保持正常。核实默认模式和显式模式各自能被独立检出，避免多个坏样本只覆盖同一条路径。")
                msg.append("若要求产生具体数据，保持状态、计数和格式正确，仅让内容错误，确认门禁确实核对结果。")
                msg.append("检查跨步骤行为时，保留前一步成功应答，只让后续承诺失效。对照漏掉后续核实的实现，并允许其他合规验证方式。")
                msg.append("区分工具在路径里和真正可用。按约定用最小输入核实前置条件与业务检查失败各自的结果。")
                msg.append("复核一个跳过核心检查却返回正常报告的对照。需要完整报告时，制造多处同时失败，核对首项之后的执行和报告，允许未约定的顺序。公开约定记录数量时，既查缺失也查重复。工具无法启动或参数不合法时，核对退出码和上次的成功报告。不要堆叠同类变体。")
            msg.append("核对部分检查未完成时的状态与报告，分清已执行、未执行和流程自身出错。"
                       "有多项结果时，要能看出成功是否掩盖了另一项的失败。"
                       "优先确认影响发布结论或实际误扣的组合，未覆盖全部组合本身不构成退修依据。")
        else:
            if stage.startswith("i"):
                msg.append("按题面列出可分别出错的核心行为，别用一项代表整组。每次将一项独立的核心行为从测试中去掉，对照只破坏它的错版。同一套例子可能少测一整种格式或运行模式，也要确认参考测试能发现该错误。非核心边界漏测只记建议。"
                           "参数化与普通展开可有相同执行结果。确认报告能否保留标签，核对每次执行与结果，别只按方法名去重。")
            msg.append("让变体与预期结果的对应关系只留在外侧。确认合格测试换位置后仍按业务结果判定。")
            msg.append("先确定冻结实现与等价实现都满足相同的公开行为，正常的测试应能在两者上执行。"
                       "独立的差分测试是可接受的测试方法。按实际业务断言判断，不凭辅助函数名或测试风格拒绝。"
                       "确认能区分行为错误，运行条件的偶然差异不能代替对业务行为的验证。要求业务文件保持原样时，核对提交原件，再用冻结实现进行测试。")
        if stage.startswith("d"):
            msg.append("候选期明确谁运行、观察什么、如何判别即可。只实测决定可行性的关键疑点，不要求完整组合实跑。")
        else:
            msg.append("实施期在约定入口使用一个合格替代和一个单处业务错误作对照。"
                       "如有误扣或漏判，记录公开依据和实际结果，并复测修订版。")
    if stage.startswith("i") and key[:2] in ("06","07","08","09","10"):
        msg.append("若对外承诺多种配置独立可用，选风险最大的一种按用户真实配置从干净起点单独消费。"
                   "核对测试本身是否补齐了本应由交付物提供的选项、依赖或初始化。根导出和公开子模块要分别消费。构造只漏掉这项公开能力的对照。")
    if stage.startswith("i") and key=="06-refactor":
        msg.append("库与命令行共用逻辑时，用独立的宿主进程调用公开 API，观察参数处理、返回值和是否意外终止宿主。")
        msg.append("模块归属应由构建工具确认。不要把本项目其他目录一律视为外部依赖。")
        msg.append("在内部用另一种合法实现复测最可能误扣的判据，优先选择改变导入方式、重导出位置或延迟加载时机的实现。"
                   "核对实际消费入口、调用关系和公开承诺。同一种错误若在不同入口有不同语义，分别从旧调用方核对。诊断中的限定名称、模块缓存登记时机只在用户明确要求时才单独计分。"
                   "变异应确实打断目标调用，别把无关编译错误当作有效证明。")
    if stage.startswith("i") and key in ("03-terminal","04-program-rebuild","10-env-build"):
        msg.append("涉及可执行脚本时，以约定环境下的真实启动和结果为准。自行简化解析首行可能会拒绝有效的解释器参数。")
    build_focus=build_review_focus(stage,key)
    if build_focus:msg.append(build_focus)
    if stage.startswith("i") and key=="04-program-rebuild":
        msg.append("若公开材料规定多种错误的先后次序，先独立推断同一输入触发两条规则时的结果，再与观察器、参考解和判据比对。"
                   "三者沿用相同代码时可能同时出错。只把必要的冲突处理规则写给用户，内部对照不公开。")
    if kind=='ratio':
        msg.append('本题按实际通过用例数除以总用例数计分，完整保留比例。每条计分用例都应独立验证重建后可观察的行为。参考解全过、空提交全部失败；环境故障不计为业务失败。')
    else:
        msg.append('本题采用二值计分，全部通过为 1，任一用例未通过为 0。参考解必须全过，原样空提交至少有一个有依据的失败。')
    if info['pipeline']=='01-bugfix':
        msg.append((HERE/'incident.md').read_text())
    else:
        msg.append("本线的公开需求由简短用户请求和可见起点共同表达，不套用 01 的故障报告写法。")
    if read("in/origin-review.json"):
        msg.append("in/ 仅供读取。in/origin-review.json 指首次来源审查，version 和 reference 无需随换版更新。核对来源字段和真实公开入口，若事实有变请给协调方证据，不要自行改记录。")
    if stage.startswith("d"):
        adapter = HERE.parents[1] / "adapters" / info["pipeline"] / "ADAPTER.toml"
        if adapter.is_file():
            choices = tomllib.loads(adapter.read_text()).get('subtypes', [])
            msg.append("subtype 可参考 " + "、".join(i['id']+"（"+i["name"]+"）" for i in choices)
                       + "。填与任务匹配的非空标识，不按旧配额或旧 d1.txt 决定是否退修。")
        msg.append("统一基座只有 agent 2000:2000。复判只移交 /workspace 普通文件、目录和可执行位，不依赖补充组、文件属主、系统配置、原容器进程或链接。")
        msg.append("在 surface 的 how_observed 中说明谁驱动输入、谁检查结果。让判据独立调用公开入口，"
                   "核对实际产物及输入变化后的行为。若多轮卡在如何证明某个内部实现步骤，"
                   "可在候选期把该要求重写为可独立复验的业务约定，并同步题面、正反例与判据。"
                   "保留真实业务问题和合法替代实现，不依赖答卷自报或机械沿用上版清单。"
                   "只做正常功能验证及必要的防御性配置检查，禁止攻击性测试。")
        msg.append("""本轮只做候选和独立验证，不提前跑模型、交付或修改引擎。聚焦能在真实起点上清晰区分正误的场景。选择适当规模，用紧凑实测证据反驳最容易出现的错误方案，并说明哪些是起点代码、哪些是作者增加的。后续实现需要公共基座可重建。题面必须让不了解出题过程的解题者能独立判断所需行为，保留足够挑战和真实工程意义。不要自行执行额外模型探测。""")
        if role == "author":
            msg.append(f"""在 work/out/ 写 CANDIDATE.md 与 candidate.json，证据留本题，文件小而完整。从 intake.json 原样复制 repo 到 repo_id 和 material.repo，commit 到 commit 和 material.commit，config_digest 到 material.superset_id。核对大小写与完整摘要。候选 JSON 按 loom-candidate.v1，verdict=PROPOSE，line_id、repo_id、category、subtype、repository、commit、instance_id、language、judge={kind}、deliverable、judged_on、material.superset_id 给出真实身份与范围。surface 非空数组，逐项给 origin(spec 或 invented) 与 how_observed；branches 数组列 theme、planned_cases、planned_functions；arms 至少说明 solution、empty 的 expected 1/0 及 how；标明确定性、泄漏、误判风险。回归可全部自写。按开头的候选检查器命令自检。最后回复 CANDIDATE REPORT 和结果。""")
        else:
            msg.append(f"""只读核对 $LINE_DIR/snap/{stage}/、gates/{stage}-schema.txt，独立实测关键假设和判别性，日志写 review/ws。若作者按旧门槛放弃，请明确 REVISE 并给一个能加工该原料的方案。若方案本身成立，忽略已撤销的原仓规模门槛，聚焦设计、真实可行性、覆盖与公平性。写 $LINE_DIR/review/{stage}-findings.md、{stage}-request.md，并在 $LINE_DIR/review/ 创建唯一判决标记 {stage}-CONVERGED 或 {stage}-REVISE。结束前核对标记文件确实存在，结论写在正文里不能代替标记。若因上轮漏写而重试，先核实已有两份意见是否仍然成立，按实际判断补齐标记。指出可复现的问题。不要因个人风格、代码行数或猜测模型能做对而反复退修。""")
    else:
        msg += [(HERE/"implementation.md").read_text(),
                f"以已收敛的 $LINE_DIR/snap/d{read('ROUND').strip()}/ 为起点，阅读对应的 review/d{read('ROUND').strip()}-findings.md。本轮为 {stage}。",
                "当前实现状态\n" + read("workspace-status.md")]
        if role == "reviewer":
            initial_note=("本题是缺陷修复。独立复现并核对公开依据后才可同意。通过时还须在同一份 findings 另起一行写 "
                          "INCIDENT_REVIEW、一个半角空格和同一摘要，只写一次。" if key=="01-bugfix" else "")
            msg.append(f"""只读核实 gates/{stage}-workspace.txt、snap/{stage}/ 和冻结的同版归档。独立复核行为，勿改作者文件。核查测试是否会吞掉超时、环境或隐藏夹具异常而记有效 0，区分确实的答卷错误。写 review/{stage}-findings.md、review/{stage}-request.md 及唯一 review/{stage}-TRIAL / -REVISE / -READY / -BLOCKED 标记。初审通过时，在 review/{stage}-findings.md 内单独一行写 PUBLIC_TRIAL 加一个半角空格和本版 task.tar 的 64 位 SHA256，只写一次，不加反引号或列表前缀。{initial_note}先用 p19 check-initial vN 只读检查格式（vN 换实际版本），再建 TRIAL 标记。已有本版完整结果时只做终审。""")
        else:
            msg.append(f"""在 work/out/{stage}-report.md 说明本轮选择、证据与版本。有同版实跑必须核对并写 work/out/{stage}-alignment.md。最后回复 IMPLEMENT REPORT，说明哪些已实测，不能代评审签字。""")
        msg.append("如同版实跑期间又确认判据或题面有实质问题，记录依据、保留实跑、暂缓签字。评审独立核查后退修，不能以补签原版代替修复。单纯引用或对账文字错误可在原版补正。")
        msg.append("有失败项时先逐项核对原输入和预期是否满足公开约定。编译、加载或安装同一处失败拖累多项时，先查第一个出错的入口，记录共同原因，不按失败条数推断难度。原测与复判一致也可能是正例错误。若一处差异连带多项失败，分开核对直接原因与组级退出码影响。不能直接把整组归成答卷错误。严禁为追求满分改判正确的模型错误。")
        if role=="author":
            msg.append('封包只用这条独立前台命令，N 换实际版本号，不接管道、重定向、分号或其他步骤。\n'
                       'cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" prepare vN\n'
                       '若已确认站点暂停、已写好新草稿且尚未封版，可把上述 prepare 换成 hold-draft 做只读检查。'
                       '禁止后台准备、长时间休眠或轮询容量。在最后一条独立前台命令明确返回退出码 75 和 '
                       'P19_PREPARE_HOLD vN 或 P19_DRAFT_HOLD vN，且无在途作业、未写本轮报告或对账时，'
                       '保留草稿，直接结束本轮，最终只写一行 P19_CAPACITY_WAIT vN。'
                       '其他错误、控制和试答中断都不能使用这个标记。恢复时先检查原回执、草稿、进程和容量。'
                       '不要重放结果未知的命令。')
            msg.append('已有初审许可且从未启动实跑时，用上面的独立前台命令把 prepare 换成 run。'
                       '容量暂停时可换成 hold-trial 只读核对。若最后这条命令退出 75，明确给出 '
                       'P19_TRIAL_HOLD vN 或 P19_CHECK_HOLD vN，无在途作业且未写本轮报告或对账，'
                       '直接结束本轮，仅回复 P19_TRIAL_WAIT vN。保留许可，不重签。已有试跑或结果未知不能使用。')
            msg.append("真实作答和同答复判齐备并核实无实质问题后，作者先独立完成本轮 alignment 里的逐项 CASE_REVIEW 和自己的签署行，再送终审。"
                       "评审尚未签字不影响作者对账。不能代写评审结论或提前创建 READY。")
        else:
            msg.append("初审许可只针对试答。不要让作者等终审签字才提交逐项核对。终审在收到作者材料后独立核查，"
                       "把自己的 CASE_REVIEW 和签署行写入本轮 findings，不沿用作者的判词。")
        msg.append("用例名称和逐项推断只记在内部。quote 默认从 instruction.md 核验，来自题面点名的独立规范时逐条写 source 相对路径。"
                   "写完自己的签字草稿后用 p19 check-review 版本号 自检。检查不会代签或重跑模型。")
    if k > 1:
        msg += [f"先按当前规则筛选历史意见。历史 SUPERDOC 的固定 arms、stub、restore-original 及上游测试数量不再适用，保留有证据的独立验题意见。先看 $LINE_DIR/review/{prior}-findings.md、{prior}-request.md 和 gates/{prior}-*。逐项回应未解决的实质问题。历史弃题或强制镜像、旧规模门槛已取消，不需要重跑旧操作。",read(f"review/{prior}-request.md")[:4800]]
    if read("in/COORD-FEEDBACK.md"):
        msg.append("本线协调记录，结合现有方案逐项核实，不替代作者和独立评审实际签字。\n" + read("in/COORD-FEEDBACK.md"))
    msg.append("现行 P19 只按真实契约和实测证据验题。历史意见中的固定臂数、次数、脚本行数、check_delivery、author_trial.py 和私有镜像交付要求已取消。站内使用已校验的官方父层，公网冷拉由接收侧另验，不在本题要求联网。保留真实退修项，勿改旧包或旧证据。")
    msg.append("查日志先确认文件列表非空，再逐个引用文件名。无需输入的查询关闭标准输入，查不到就明确记录。"
               "只读查询和首次运行的小样例设置相称的短超时。容器内的独立小探针在容器内逐个限时，保留返回状态与日志。"
               "异常后先检查进程和已有结果，不盲目重复。不要把短限时套到正常编译、整套测试或正式验题。")
    msg.append("自测脚本按场景选组。新增单项对照先单跑，按完整耗时分批。慢样本逐个调用，别把长循环塞进一条 Bash。"
               "每项单独保留状态和报告。中断后先查进程与本版 report.json，区分仍在运行、未执行、执行故障和真实失分。"
               "相同输入和配置的有效自测只需引用，只补缺失证据。"
               "若修改共享判据，按受影响的范围复测。只改说明文字不要求全套重测。"
               "不要为满足旧摘要或组数保留错误判据。正式对照、作答和复判仍须绑定最终版本。")
    msg.append("自测与独立抽检只做足以区分问题的对照。模拟缺工具时仅在一次性故障容器中遮盖目标，勿移动、删除或改整棵工具链。例：Go 独立安装在 /usr/local/go 时，docker run 可加 --tmpfs /usr/local/go/bin:ro,size=1m,mode=755，先核实 go 确实不可用，再检查失败原因和无有效分。限制探针运行时间并保存退出码，区分探针本身故障和真实测量结果。正式对照与作答不使用这种故障挂载。")
    msg.append("容器自测先用正式入口的用户、工作目录和镜像 PATH 检查工具及只读挂载权限。"
               "直接执行工具，需要 shell 时优先用非登录的 sh -c。若提示命令缺失，先核实登录脚本是否重置 PATH。"
               "正式入口仍缺工具就修环境，不能靠临时补装或手改 PATH 过验。记录准备、实测、清理的时间与各自退出码。首条装置错误先停批修正，保留日志。不要让 tail 或清理命令盖掉真实退出码。大目录避免向已有树覆盖 docker cp、递归 chown 和重复 checkout。")
    msg.append("旧稿和旧请求只用于追溯，不按旧哈希强制拷贝到公开工作区。若保留 TASK.md 等题面副本，请与 instruction.md 及实际运行配置逐条核对。"
               "候选使用 check_candidate.py。历史 IMAGE.json、official_precheck.sh、leakscan.sh、check_delivery.py、run_arms.py 的镜像格式不再适用，勿为复现旧失败重新执行。"
               "若首场对照就缺观测记录，先单测该场景修通采集。相同输入和配置的对照请引用原始证据，改动后优先复测受影响项。正式验题仍按最终包走全流程。")
    if role=="reviewer" and stage.startswith("i"):
        msg.append("先按公开题面和直接引用的材料推断预期，再核对隐藏判据。若有重复条目、相互作用的错误、顺序或边界，检查是否存在另一种合理解释，并核对实际执行方式。用能区分行为的例子说明问题。已签发实跑的版本若仅需补对账，仍沿用实跑；确须改题才新建版本。")
    if stage.startswith("d"):
        msg.append("本轮到候选结论为止。先交实测与可行性结论，正式判分、打包和完整复验在实施阶段完成。")
    msg.append("判决按实际影响分级。非核心边界漏测记建议，允许交付。实测重大问题按公开约定退修。")
    if stage.startswith("i"):
        msg.append("涉及时钟、有效期、随机数或并发顺序时，用可控输入检验临界值，避免靠真实耗时或 sleep 碰边界。"
                   "在受影响的私有自测中对照逐项结果。相同输入偶尔变分就修判据，不能重跑到碰巧一致。")
        msg.append("每次追加私有自测前，先明确哪种结果会改变判决。能区分正确实现和关键错误、已知阻断有结论，就推进当前阶段。"
                   "不要为凑数量批量改名、换等价写法或重跑已有有效证据。"
                   "整改举例不限定合格写法。用真实调用和产物判定行为，避免把参考解的变量名、函数边界或某种调用写法当成唯一正确答案。"
                   "确有迁移、重构等结构要求时，只核实公开约定的实际使用关系。"
                   "泄露、环境故障、参考解错误、误扣合格答案、核心功能缺失仍满分，均须退修。实答通过也不能掩盖已证实的问题。"
                   "没有实证的疑点和非核心边界漏测记建议，不为扩大覆盖单独开新版本。")
        if k > 1:
            msg.append(revision_focus(role))
    if stage.startswith("i"):
        msg.append("判分时保留 /logs/verifier 挂载目录的原所有者，不能递归 chown 日志目录。"
                   "保持答题用户隔离，并确认 Harbor 在清理容器前能从宿主读到分数。")
    msg.append(disconnect_hint(line,role,source,n))
    return "\n\n".join(x.strip() for x in msg if x.strip()) + "\n"

def review_source(line, number):
    """Reuse an already bound input when retrying the same candidate review."""
    if not re.fullmatch(r"[1-9]\d*", number):
        raise ValueError("invalid candidate number")
    folder = line / "in"
    src = folder / f"review-d{number}.txt"
    if folder.resolve() != folder or src.is_symlink():
        raise ValueError("unexpected review path")
    bound = False
    for marker in folder.glob("with-inbox-reviewer-r*.binding.json"):
        if marker.is_symlink() or not marker.is_file():
            raise ValueError("invalid review record")
        entry = json.loads(marker.read_bytes())
        if entry["original"] != src.name:
            continue
        key = f"with-inbox-reviewer-r{entry['round']}"
        prompt = folder / (key + ".txt")
        source = folder / (key + ".source")
        if (entry["role"] != "reviewer" or marker.name != key + ".binding.json"
                or not src.is_file() or not src.stat().st_size
                or src.stat().st_nlink != 1
                or digest(src.read_bytes()) != entry["original_sha256"]
                or prompt.is_symlink() or not prompt.is_file()
                or digest(prompt.read_bytes()) != entry["prompt_sha256"]):
            raise ValueError("bound candidate review input changed")
        if entry.get("source") is not None and (
                entry["source"] != source.name or source.is_symlink()
                or not source.is_file() or source.stat().st_nlink != 1
                or digest(source.read_bytes()) != entry["original_sha256"]):
            raise ValueError("frozen candidate input changed")
        bound = True
    if not bound and src.exists() and (not src.is_file() or src.stat().st_nlink != 1):
        raise ValueError("unsafe unbound input")
    return "reuse" if bound else "render"


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--review-source":
        print(review_source(Path(sys.argv[2]), sys.argv[3]))
        return
    line, role, src, num = sys.argv[1:]
    line, src, n = Path(line), Path(src), int(num)
    msg = compose(line, role, src, n).encode()
    fn = line/"in"/f"with-inbox-{role}-r{n}.txt"
    msg_file = fn.with_suffix(".binding.json")
    source = fn.with_suffix(".source")
    if src.is_symlink() or not src.is_file():
        raise ValueError("expected a regular dispatch input")
    raw = src.read_bytes()
    record = dict(original=src.name, source=source.name, original_sha256=digest(raw),
                  prompt_sha256=digest(msg), role=role, round=n)
    for p,body in ((source,raw),(fn,msg),(msg_file,json.dumps(record,sort_keys=True).encode())):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)):
            raise ValueError("unexpected dispatch artifact")
        if p.exists():
            if p.read_bytes()!=body:raise ValueError("prior prompt must be inspected")
        else:
            with p.open("xb") as f:f.write(body)
    inbox = line/"in"/f"INBOX-{role}.md"
    if inbox.exists():
        inbox.rename(inbox.with_name(f"INBOX-{role}-delivered-r{n}.md"))

if __name__=="__main__":
    main()
