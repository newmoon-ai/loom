"""Material handoff for a native P19 candidate round, without generating a proposal."""
import re

LANES = {
    '01': '缺陷修复', '02': '功能开发', '03': '终端任务', '04': '程序重建',
    '05': '按规格建仓', '06': '仓库重构', '07': '依赖迁移', '08': '持续集成',
    '09': '测试工程', '10': '环境与构建',
}


def material(repo, lane, previous=()):
    """Expose the repo, category and earlier categories, never another task's contents."""
    if not isinstance(repo, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*__[A-Za-z0-9_.-]+', repo):
        raise ValueError('invalid repository')
    if lane not in LANES or isinstance(previous, (str, bytes)):
        raise ValueError('invalid category')
    seen = set(previous)
    if not seen.issubset(LANES) or lane in seen:
        raise ValueError('invalid or duplicate category')
    result = [
        f'原料仓库 {repo}，本线类别为{LANES[lane]}。',
        '从上游镜像、手册和实际代码出发。候选作者自行选择有价值的用户问题，设计起点、任务和独立测试。'
        '候选评审用同一份材料核实可行性、难度和题意，双方对齐后交给实现阶段。原仓没有现成测试也可自行编写。',
    ]
    if seen:
        categories = '、'.join(LANES[k] for k in sorted(seen))
        result.append(f'同仓已有{categories}方向。候选作者和评审需确认用户问题、核心考点及测试均独立，不能仅换说法或改名。')
    return ''.join(result)
