import argparse
import json
import logging
import os
from datetime import date, datetime
from logging.handlers import RotatingFileHandler

from .service import KST, RUNTIME, atomic_json, daemon, instance_lock, load_env, ready_settings, safe_error, workbook_path


def sample(day, index):
    from .editorial import build_story
    from .intake import read_research
    from .production import produce

    with instance_lock(RUNTIME):
        items = read_research(workbook_path(), day)
        if not items or not 1 <= index <= len(items):
            raise RuntimeError('The requested date/index has no completed research item')
        item = items[index - 1]
        folder = RUNTIME / 'sample' / f"{day}-{item['paper_id']}-art-direction"
        folder.mkdir(parents=True, exist_ok=True)
        story_file = folder / 'story.json'
        if story_file.is_file():
            story = json.loads(story_file.read_text(encoding='utf-8'))
        else:
            story = build_story(item, folder / 'editorial')
            atomic_json(story_file, story)
        video = produce(story, folder)
        from .visual_qa import review_render
        timeline = json.loads((folder / 'timing.json').read_text(encoding='utf-8'))
        report = review_render(story, folder, video, timeline)
        if not report['passed']:
            raise RuntimeError('Sample failed visual review: ' + ' '.join(report['problems']))
        print(video)


def main():
    parser = argparse.ArgumentParser(description='AI Research Shorts')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('doctor')
    commands.add_parser('run')
    demo = commands.add_parser('sample')
    demo.add_argument('--day', type=date.fromisoformat, default=datetime.now(KST).date())
    demo.add_argument('--index', type=int, default=1)
    args = parser.parse_args()
    for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[name] = '1'
    if os.name == 'nt' and args.command != 'doctor':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL_PRIORITY_CLASS

    try:
        load_env()
        if args.command == 'doctor':
            settings = ready_settings()
            print(json.dumps(settings, indent=2))
            return int(not all(settings.values()))
        if args.command == 'sample':
            sample(args.day, args.index)
        else:
            RUNTIME.mkdir(parents=True, exist_ok=True)
            log = RotatingFileHandler(RUNTIME / 'service.log', maxBytes=2_000_000, backupCount=3, encoding='utf-8')
            logging.basicConfig(handlers=[log, logging.StreamHandler()], level=logging.INFO,
                                format='%(asctime)s %(levelname)s %(name)s %(message)s')
            daemon()
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        logging.error('%s', safe_error(exc))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
