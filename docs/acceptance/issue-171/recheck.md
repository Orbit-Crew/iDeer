---
id: acceptance-issue-171-recheck
kind: evidence
status: current
owner: repository maintainers
scope: reproducible audit and unexecuted installation recheck plan for issue 171
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #171 复验入口与未完成项

## 可重做的原件审计

需要含固定 Git 对象的两个本地 clone，不需要启动 Gateway、提供模型凭据或安装应用。将下列代码原样保存为 Server 忽略目录 `dev-log/issue-171-verify.py`，从 Server 根执行 `python dev-log/issue-171-verify.py --desktop <Desktop-clone>`。可以用 `--server <Server-clone>` 指定 Server。它只读 Git 对象和追加的 Markdown，不读取 profile 配置，不修改原件。异常或 assert 失败时退出非零。

脚本检查所有索引文件字节数与 SHA-256、源文件集合、原始场景/子例统计、每个子例定位与原值、46 条依赖逐字收录、缺件集合、10 份服务端清单以及有限的路径残留统计。场景级与原规格的覆盖判断仍需人工审查各票映射，不能把脚本通过理解为安装链路通过。

```python
from pathlib import Path
import argparse
import collections
import hashlib
import json
import re
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument('--server', type=Path, default=Path('.'))
parser.add_argument('--desktop', type=Path, required=True)
args = parser.parse_args()
server = args.server.resolve()
desktop = args.desktop.resolve()
sref = 'b885014730dfae067998d60f40fdee16b68bb1b4'
dref = '22d968f8363a2609c48970eabbaacaac557a65bf'
sbase = 'f77261ce86a8efb87b49b1c5687230b36a85e876'

def git(repo, *arguments):
    return subprocess.check_output(['git', '-C', str(repo), *arguments])

def original(repo, ref, path):
    return git(repo, 'show', ref + ':' + path)

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def load(repo, ref, path):
    return json.loads(original(repo, ref, path).decode('utf-8', errors='replace'))

source_text = (server / 'docs/acceptance/issue-171/sources.md').read_text(encoding='utf-8')
pattern = r'^\| #(\d+) \| (iDeer(?:-Desktop)?) \| `([0-9a-f]{40})` \| \[([^]]+)\]\([^\n]+\) \| (\d+) \| `([0-9a-f]{64})` \|$'
indexed = re.findall(pattern, source_text, re.MULTILINE)
assert len(indexed) == 197
indexed_keys = set()
for number, repo_name, ref, path, size, digest in indexed:
    repo = desktop if repo_name == 'iDeer-Desktop' else server
    assert ref == (dref if repo_name == 'iDeer-Desktop' else sref)
    blob = original(repo, ref, path)
    assert len(blob) == int(size) and sha(blob) == digest, path
    key = (int(number), repo_name, path)
    assert key not in indexed_keys
    indexed_keys.add(key)

expected_keys = set()
scenarios = collections.Counter()
cases = collections.Counter()
normalized = collections.Counter()
dependencies = 0
path_fields = 0
path_files = set()
manifest_count = 0
missing = {}
canonical_manifest = None
for number in range(112, 124):
    date = '20261028' if number == 112 else '20261029'
    folder = f'docs/acceptance/issue-{number}/evidence/installed-{date}'
    files = git(desktop, 'ls-tree', '-r', '--name-only', dref, '--', folder).decode().splitlines()
    for path in files:
        expected_keys.add((number, 'iDeer-Desktop', path))
    for path in [f'docs/acceptance/issue-{number}/installed-{date}.md', f'scripts/acceptance/issue-{number}/desktop.cjs', f'scripts/acceptance/issue-{number}/run.ps1', f'scripts/acceptance/issue-{number}/server.py']:
        expected_keys.add((number, 'iDeer-Desktop', path))
    expected_keys.add((number, 'iDeer', f'docs/acceptance/issue-{number}/report.md'))
    result = load(desktop, dref, folder + '/result.json')
    command = load(desktop, dref, folder + '/command.json')
    assert command['exitCode'] == 1
    correction = (server / f'docs/acceptance/issue-{number}/correction-171.md').read_text(encoding='utf-8')
    for scene, facts in result['scenarios'].items():
        scenarios[facts['status']] += 1
        assert f'| {scene} |' in correction
        if not facts['cases']:
            assert f'| {facts["status"]} | unexecuted | cases 为空' in correction
        for index, case in enumerate(facts['cases']):
            status = case['status']
            verdict = status if status in ('passed', 'unexecuted', 'incomplete') else 'incomplete'
            cases[str(status)] += 1
            normalized[verdict] += 1
            pointer = f'/scenarios/{scene}/cases/{index}'
            expected_row = f'| `{pointer}` | `{case["name"]}` | `{status}` | {verdict} |'
            assert expected_row in correction, pointer
            if 'dependency' in case:
                dependencies += 1
                assert f'```text\n{case["dependency"]}\n```' in correction, pointer
    def scan(value):
        global path_fields
        if isinstance(value, dict):
            for child in value.values():
                scan(child)
        elif isinstance(value, list):
            for child in value:
                scan(child)
        elif isinstance(value, str) and (re.search(r'profile-[AB].*settings\.json', value, re.I) or re.search(r'AppData[\\/]', value, re.I)):
            path_fields += 1
            path_files.add(path)
    for path in files:
        if path.endswith('.json'):
            scan(load(desktop, dref, path))
    missing[number] = [name for name in ['request-summary.json', 'server-source-files.json'] if folder + '/' + name not in files]
    path = folder + '/server-source-files.json'
    if path in files:
        manifest_count += 1
        manifest = load(desktop, dref, path)
        digest = sha(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode())
        assert len(manifest) == 2195 and digest == result['serverSourceSHA256']
        if canonical_manifest is None:
            canonical_manifest = manifest
        assert canonical_manifest == manifest
assert indexed_keys == expected_keys
assert scenarios == {'passed': 21, 'incomplete': 13, 'unexecuted': 15}
assert normalized == {'passed': 88, 'unexecuted': 46, 'incomplete': 19}
assert sum(cases.values()) == 153 and dependencies == 46
assert path_fields == 64 and len(path_files) == 38
assert {n for n, values in missing.items() if values} == {116, 123}
assert manifest_count == 10
request = ''.join(f'{sbase}:{row["path"]}\n' for row in canonical_manifest).encode()
stream = subprocess.run(['git', '-C', str(server), 'cat-file', '--batch'], input=request, capture_output=True, check=True).stdout
position = 0
for row in canonical_manifest:
    end = stream.index(b'\n', position)
    size = int(stream[position:end].split()[-1])
    assert sha(stream[end + 1:end + 1 + size]) == row['sha256'], row['path']
    position = end + 1 + size + 1
paths = git(server, 'ls-tree', '-r', '--name-only', sbase, '--', 'backend').decode().splitlines()
assert {p for p in paths if p.endswith('.py')} == {row['path'] for row in canonical_manifest}
print('197 sources; 49 scenarios; 153 cases; 46 exact dependencies; 10 manifests x 2195 files; 64 path fields in 38 files; missing evidence only #116/#123: verified')
```

预期审计摘要是 197 sources、49 scenarios、153 cases、46 exact dependencies、10 manifests x 2195 files、64 path fields in 38 files，缺件仅 #116/#123。此摘要是原件一致性检查结果，不是 49 个场景通过。

## 新安装组合复验计划

以下全部为 unexecuted，无本次执行者或执行日期。由原功能票实施者和跨仓验收维护者负责执行，维护者负责确认；本记录不代签。每票具体操作与预期在对应 correction-171.md 的规格映射中，不能只重跑其已有通过子例。

1. 选定新的 Server/Desktop/Runtime/组件组合，记录各提交及工作树差异、安装包与 ASAR 实物 SHA-256、依赖锁、配置摘要和 Windows 完整版本。Server #167/#169/#170 目前 closed，仍须确认新组合确实含修复。Desktop #37/#39/#40/#41/#42/#43 及真实模型、provider、受控资料、双 UI 条件未满足时，受影响项保持 unexecuted。
2. 核对并修复 Desktop 验收脚本的 UTF-8 读取和状态覆盖记录问题，使用独立 verdict 字段承载验收结果，保留 httpStatus/taskStatus。退出、进程清理和完整 steps 分别记录；不把 null 退出码写成 0。原驱动的历史执行参数在 command.json 只有值，没有完整 shell argv，不能凭示例声称已恢复精确历史命令。
3. 在 Windows 按 Desktop `scripts/acceptance/issue-<n>/run.ps1` 实际 param 定义调用。入口必填为 `-State`、`-Installer`，还要显式绑定 `-Node`、`-ServerRoot`、`-ServerPython`；有 `-ConfigRoot`/`-Model` 的票也显式绑定。State 必须是对应 `artifacts/issue-<n>/` 下不存在的新目录。这些是已有入口，不代表已完整实现全部原票步骤；先补齐逐票缺口再执行，不直接复用硬编码路径或历史包。
4. 新轮分别保存 command 原始调用、完整 steps、result、installation、ready、逐文件 server-source-files、request-summary、固定件/驱动/配置摘要和清理结果。#116/#123 特别补齐两类缺件；每个请求摘要绑定轮次、任务/Run、范围、字节数和摘要，不存凭据、原始 profile、无关账号资料。新归档的路径用稳定占位符，图片人工检查，追加净化日志；保留原始文件指纹和净化变换说明。
5. 按原票操作逐必需子例核对固定输出、权限/版本/来源及副作用，记录步骤、实测、退出码、耗时和证据定位。真实 UI 与人工可用性记录单列执行者，自动套件结果也单列。model-echo 缺工具挂载不能用 selection snapshot 代替；空 cases 或未执行子例不能聚合 passed。#118/#123 必须提供新的成功原件，修复后仍失败就保留 failed。
6. 所有匹配新候选的必需现代 Windows 项通过、补件和净化检查完成后再评估关票；仅 Win7 保留给 #131，列出同组 T112 至 T123 场景、各依赖/兼容补丁、最终安装组合和维护者。没有现代 Windows 的通过记录，不把工作移交 Win7 来消除阻塞。

示例只说明调用形状，不是已运行的命令。先从每票 param 确认哪些可选项存在，再将占位符替换为新候选的真实参数并保存实际 argv：

```powershell
& ./scripts/acceptance/issue-123/run.ps1 -State $freshState -Installer $candidateInstaller -Node $candidateNode -ServerRoot $candidateServerRoot -ServerPython $candidateServerPython
```

#113/#114 的真实问答/双入口/失败语义、#115 的发布治理与团队检索、#116/#117 的生产取材/代表关系/范围问答、#118/#119 的实际 Wiki 正文/导航、#120/#121 的冻结包内容与偏好用户路径、#122 的脚本审批/环境/撤销/仅补传、#123 的工具发现/受控读写/隔离/目录及脚本拒绝，均按各原票完整场景重验。既有安装驱动没有覆盖的操作必须补入口，不以分层套件覆盖声明免验。
