"""Display actual results from a completed runner batch; never executes SQL."""
import argparse
import json
from pathlib import Path
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')


def show(run, section):
    summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
    tests = json.loads((run / 'unittest-results.json').read_text(encoding='utf-8'))
    if not (summary['status'] == 'PASS' and tests['successful'] and tests['mode'] == 'full'
            and tests['run'] > 0 and all(tests[k] == 0 for k in ['failures', 'errors', 'skipped'])):
        raise ValueError('该批次没有完整通过，请查看原始摘要与失败日志。')
    step = next(x for x in summary['steps'] if x['name'] == 'full-tests')
    path = (run / step['log']).resolve()
    if not path.is_relative_to(run.resolve()):
        raise ValueError('日志路径超出本次运行目录。')
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    print('Week12 实际执行结果 / 读取本次日志，不重新运行实验')
    print('批次：', summary['run_id'])
    print('原始日志：', path)
    print('完整测试：', tests['run'], '项；失败/错误/跳过均为 0\n')
    tags = (['W12-SALE-RESULT', 'W10-O01 sale:', 'W10-O04 sale fund failure']
            if section == 'sale' else ['W12-RECEIVE-RESULT', 'W12-RECEIVE-ROLLBACK'])
    for tag in tags:
        matches = [(i, line) for i, line in enumerate(lines, 1) if tag in line]
        if len(matches) != 1:
            raise ValueError(f'结果标记 {tag} 应出现一次，实际 {len(matches)} 次；请使用更新代码后生成的新日志。')
        number, line = matches[0]
        print(f'--- {tag} / 原始日志第 {number} 行 ---')
        if tag.startswith('W12-'):
            payload = line.split(tag, 1)[1].strip()
            print(json.dumps(json.loads(payload), ensure_ascii=False, indent=2))
        else:
            print(line[line.index(tag):])
        print()
    print('此画面只展开原始日志中的实际字段；解释与预期见录制指南。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--section', required=True, choices=['sale', 'receipt'])
    args = parser.parse_args()
    try:
        show(args.run, args.section)
    except (OSError, ValueError, KeyError, StopIteration) as error:
        parser.exit(1, f'无法展示：{error}\n')
