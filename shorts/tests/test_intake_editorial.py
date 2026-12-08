import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from shorts_agent.editorial import RESEARCH_SCENES, SCENE_KINDS, build_story, validate_story
from shorts_agent.intake import paper_id, read_research


DAY = date(2026, 12, 4)
SOURCE = 'https://arxiv.org/abs/2609.01234'
ITEM = {'title': 'Tabular prediction', 'source_url': SOURCE, 'published_date': '2026-12-03'}


def story_fixture():
    return {
        'title': '표 데이터 예측의 새로운 방법',
        'description': '표 데이터 예측 실험의 조건과 결과를 소개합니다.',
        'hashtags': ['#인공지능'],
        'source_url': SOURCE,
        'evidence': [
            {'id': 'method', 'url': SOURCE, 'locator': '§ 3', 'claim': '모델은 표에 학습됩니다.'},
            {'id': 'result', 'url': SOURCE, 'locator': 'Table 2', 'claim': '시험 데이터의 정확도는 88%였습니다.'},
        ],
        'scenes': [
            {'kind': kind, 'heading': '표 데이터', 'narration': '표 데이터의 예측 방법을 알아봅니다.',
             'caption': '표 데이터의 예측', 'source_ref': {'method': 'method', 'results': 'result'}.get(kind),
             'visual_nodes': ['표 데이터', '예측 결과']}
            for kind in SCENE_KINDS
        ],
    }


def planned_story_fixture():
    facts = story_fixture()['evidence']
    scenes = []
    layouts = ('hero', 'timeline', 'mechanism', 'flow', 'comparison', 'matrix', 'flow', 'takeaways')
    for kind, layout in zip(RESEARCH_SCENES, layouts):
        scenes.append({
            'kind': kind, 'heading': f'표 데이터 {kind}',
            'narration': '표 데이터의 변화를 확인합니다. 연구팀은 입력 자료를 나눠서 예측 결과를 다시 비교했습니다.',
            'subtitles': ['표 데이터의 변화', '입력 자료별 예측 비교'],
            'source_ref': 'result' if kind in {'hook', 'results', 'comparison', 'takeaway'} else 'method',
            'visual_nodes': ['입력 표', '예측값'],
            'metrics': [{'label':'시험 자료','value':88,'unit':'%'}] if layout == 'comparison' else [],
            'visual': {
                'kind': layout, 'caption': '입력 표를 처리하고 나온 시험 자료의 예측값을 확인합니다.',
                'framing': 'open' if layout != 'matrix' else 'panel',
                'motion': 'trace' if layout in {'flow', 'mechanism'} else 'focus',
                'nodes': [{'label':'입력 표','detail':'서로 다른 행'}, {'label':'예측값','detail':'시험 자료 산출값'}],
                'links': [{'from':0,'to':1,'label':'표 데이터 전처리'}] if layout in {'flow','mechanism','timeline'} else [],
                'metric_direction': 'higher' if layout == 'comparison' else 'neutral',
                'stock': {'kind':'none','query':'','terms':[],'reason':''},
            },
        })
    return {
        'title': '표 데이터 분석 예측값 확인 #Shorts', 'title_lines': ['표 데이터 분석','예측값 확인'],
        'source_url': SOURCE, 'evidence': facts, 'scenes': scenes,
        'visual_plan': {'concept':'입력 표에서 예측값이 나오는 과정을 시간 순서대로 설명',
                        'palette': {'background':'#0b1120','surface':'#15223b','accent':'#81e9c1','secondary':'#b9a2ff'},
                        'title_layout':'cinematic'},
        'youtube': {
            'summary':'표 데이터 분류의 시험 정확도는 88%였습니다.', 'paper_title':'Tabular prediction',
            'authors':'Example Researcher', 'affiliation':'Example University', 'published_date':'2026-12-03',
            'findings': [{'text': row, 'source_ref': 'result'} for row in
                         ['시험 정확도 88%', '시험 자료는 2개임', '입력 처리 단계는 1개임']],
            'limitation': {'text':'시험 자료 범위로 제한됨','source_ref':'method'}, 'topic_hashtags':['#표데이터'],
        },
    }


def directed_story_fixture():
    story = planned_story_fixture()
    for scene in story['scenes']:
        props = [{'id':'data', 'shape':'grid', 'label':'관측 데이터', 'tone':'accent',
                  'from':[12, 27, 75, 31, 100], 'to':[12, 38, 75, 31, 100],
                  'cue':1, 'metric':None, 'points':[]}]
        for index, _ in enumerate(scene['metrics']):
            props.append({'id':f'value-{index}', 'shape':'metric', 'label':'', 'tone':'accent',
                          'from':[10, 15, 40, 12, 0], 'to':[10, 15, 40, 12, 100],
                          'cue':1, 'metric':index, 'points':[]})
        scene['direction'] = {'beat':'표 입력이 예측 모델로 이동합니다.', 'background':'background',
                              'caption_y':80, 'transition':'cut', 'stock_focus_x':50, 'objects':props}
    return story


class ReadResearchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workbook = Path(temporary.name) / 'briefing.xlsx'
        self.export = self.workbook.parent / 'research_json' / f'{DAY}.json'
        self.export.parent.mkdir()

    def put_snapshot(self, items, day=DAY):
        self.export.write_text(json.dumps({'briefing_date': str(day), 'research': items}), encoding='utf-8')

    def put_workbook(self, *, completed, research=True):
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Research'
        headings = ['Briefing Date', 'Field', 'Title', 'Summary', 'Difference', 'Relevance', 'Idea',
                    'Source URL', 'GitHub URL', 'Published Date', 'Institution', 'Type', 'DOI', 'Record ID']
        for column, heading in enumerate(headings, 2):
            sheet.cell(6, column, heading)
        if research:
            for row, day in enumerate([date(2026, 12, 2), DAY], 7):
                for column, value in enumerate([day, 'AI', 'Workbook paper', '요약', '차별점', '관련성', '아이디어',
                                                'https://arxiv.org/pdf/2609.01234v4.pdf', None, date(2026, 12, 3),
                                                'Institution', 'Preprint', '10.48550/arXiv.2609.01234', None], 2):
                    sheet.cell(row, column, value)
        log = workbook.create_sheet('Automation Log')
        for column, heading in enumerate(['Briefing Date', 'Run ID', 'Started At', 'Ended At', 'Collected Count',
                                          'Briefing Status', 'Excel Status', 'Slack Status'], 2):
            log.cell(6, column, heading)
        for row, (day, status) in enumerate([(date(2026, 12, 3), 'Success'),
                                            (DAY, 'Success' if completed else 'Failed')], 7):
            for column, value in enumerate([day, 'test-id', None, datetime(2026, 12, 4, 9), 1,
                                            'Partial', status, 'Pending'], 2):
                log.cell(row, column, value)
        workbook.save(self.workbook)

    def test_dated_json_has_priority_over_workbook_and_latest(self):
        self.put_workbook(completed=True)
        self.put_snapshot([ITEM])
        self.export.with_name('latest.json').write_text('{}', encoding='utf-8')
        self.assertEqual(read_research(self.workbook, DAY)[0]['title'], ITEM['title'])

    def test_confirmed_empty_snapshot_is_ready_without_workbook(self):
        self.put_snapshot([])
        self.assertEqual(read_research(self.workbook, DAY), [])

    def test_limits_a_completed_day_to_three_unique_papers(self):
        papers = [dict(ITEM, source_url=f'https://example.org/paper/{i}') for i in range(4)]
        self.put_snapshot([papers[0], *papers])
        items = read_research(self.workbook, DAY)
        self.assertEqual([item['source_url'] for item in items],
                         [paper['source_url'] for paper in papers[:3]])

    def test_incomplete_day_stays_pending_even_with_research_rows(self):
        self.put_snapshot([], day=date(2026, 12, 3))
        self.put_workbook(completed=False)
        self.assertIsNone(read_research(self.workbook, DAY))

    def test_invalid_snapshot_waits_for_completed_workbook_then_reads_only_target(self):
        self.export.write_text('{', encoding='utf-8')
        self.put_workbook(completed=True)
        original = self.workbook.read_bytes()
        records = read_research(self.workbook, DAY)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['title'], 'Workbook paper')
        self.assertEqual(records[0]['paper_id'], paper_id(ITEM))
        self.assertEqual(records[0]['published_date'], '2026-12-03')
        self.assertEqual(self.workbook.read_bytes(), original)

    def test_completed_workbook_with_no_matching_rows_is_empty(self):
        self.put_workbook(completed=True, research=False)
        self.assertEqual(read_research(self.workbook, DAY), [])

    def test_unavailable_workbook_stays_pending(self):
        self.workbook.write_bytes(b'incomplete workbook download')
        self.assertIsNone(read_research(self.workbook, DAY))

    def test_doi_arxiv_and_marketing_variants_share_id(self):
        first = paper_id(ITEM)
        second = paper_id({'source_url': 'https://export.arxiv.org/html/2609.01234v3?utm_source=x'})
        third = paper_id({'source_url': 'https://doi.org/10.48550/ARXIV.2609.01234'})
        self.assertRegex(first, re.compile('^[a-f0-9]{24}$'))
        self.assertEqual(first, second)
        self.assertEqual(first, third)
        self.assertEqual(paper_id({'source_url': 'https://dx.doi.org/10.1000/Sample'}),
                         paper_id({'source_url': 'https://publisher.example/doi/10.1000/sample?utm_source=x'}))
        self.assertNotEqual(first, paper_id({'source_url': 'https://arxiv.org/abs/2609.01235'}))


class StoryTests(unittest.TestCase):
    def test_creative_story_accepts_one_unrestricted_scene_and_checks_sources(self):
        story = creative_story_fixture()
        self.assertEqual(validate_story(story), story)
        story['scenes'][0]['source_refs'] = ['unknown']
        with self.assertRaisesRegex(ValueError, 'evidence'):
            validate_story(story)

    def test_new_editorial_requires_a_visual_plan_but_old_drafts_are_readable(self):
        old = story_fixture()
        self.assertIs(validate_story(old), old)
        with self.assertRaisesRegex(ValueError, 'require a visual plan'):
            validate_story(old, require_visual_plan=True)

    def test_planned_story_rejects_disconnected_figures_and_unreported_metrics(self):
        story = planned_story_fixture()
        self.assertIs(validate_story(story, require_visual_plan=True), story)
        story['scenes'][2]['visual']['links'] = []
        with self.assertRaisesRegex(ValueError, 'linked nodes'):
            validate_story(story, require_visual_plan=True)
        story = planned_story_fixture()
        story['scenes'][4]['metrics'][0]['value'] = 99
        with self.assertRaisesRegex(ValueError, 'exact value'):
            validate_story(story, require_visual_plan=True)

    def test_ai_can_reorder_research_scenes_and_leave_out_an_optional_role(self):
        story = planned_story_fixture()
        story['scenes'][1], story['scenes'][2] = story['scenes'][2], story['scenes'][1]
        story['scenes'] = [scene for scene in story['scenes'] if scene['kind'] != 'comparison']
        story['scenes'][1]['narration'] += ' 같은 자료로 반복해서 시험했습니다.'
        story['scenes'][1]['subtitles'].append('같은 자료로 반복 시험')
        self.assertIs(validate_story(story, require_visual_plan=True), story)

    def test_validation_requires_order_and_result_evidence(self):
        story = story_fixture()
        self.assertIs(validate_story(story), story)
        story['scenes'][3]['source_ref'] = 'missing'
        with self.assertRaisesRegex(ValueError, 'evidence'):
            validate_story(story)
        story = story_fixture()
        story['scenes'][0], story['scenes'][1] = story['scenes'][1], story['scenes'][0]
        with self.assertRaisesRegex(ValueError, 'scene'):
            validate_story(story)

    def test_validation_rejects_evidence_from_another_paper(self):
        story = story_fixture()
        story['evidence'][1]['url'] = 'https://arxiv.org/abs/2609.01235'
        with self.assertRaisesRegex(ValueError, 'primary paper'):
            validate_story(story)

    @patch('shorts_agent.editorial._codex_prefix', return_value=['codex.exe'])
    @patch('shorts_agent.editorial.subprocess.run')
    def test_revision_checks_web_activity_and_passes_feedback(self, run, _prefix):
        previous = story_fixture()

        def complete(command, **options):
            self.assertIn('--ignore-user-config', command)
            self.assertIn('--search', command)
            self.assertIn('--ephemeral', command)
            self.assertIn('forced_login_method="chatgpt"', command)
            self.assertIn('한국어 표현을 간결하게', options['input'])
            self.assertIn(previous['title'], options['input'])
            self.assertNotIn('OPENAI_API_KEY', options['env'])
            self.assertNotIn('SHORTS_PIXABAY_API_KEY', options['env'])
            destination = Path(command[command.index('--output-last-message') + 1])
            schema_path = Path(command[command.index('--output-schema') + 1])
            self.assertEqual(schema_path.parent, destination.parent)
            schema = json.loads(schema_path.read_text(encoding='utf-8'))
            self.assertNotIn('youtube_visibility', schema['properties'])
            self.assertIn('creative', schema['properties'])
            destination.write_text(json.dumps(creative_story_fixture(), ensure_ascii=False), encoding='utf-8')
            event = {'type': 'item.completed', 'item': {'type': 'web_search', 'query': SOURCE}}
            return subprocess.CompletedProcess(command, 0, json.dumps(event), '')

        run.side_effect = complete
        with tempfile.TemporaryDirectory() as temporary, patch.dict(
            os.environ, {'OPENAI_API_KEY': 'dummy', 'SHORTS_PIXABAY_API_KEY': 'dummy'}
        ):
            result = build_story(ITEM, Path(temporary), feedback='한국어 표현을 간결하게', previous=previous)
        self.assertEqual(result, {**creative_story_fixture(), 'youtube_visibility': 'public'})

    @patch('shorts_agent.editorial._codex_prefix', return_value=['codex.exe'])
    @patch('shorts_agent.editorial.subprocess.run')
    def test_story_without_a_completed_web_search_is_rejected(self, run, _prefix):
        run.return_value = subprocess.CompletedProcess([], 0, '{}', '')
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, 'web search'):
                build_story(ITEM, Path(temporary))

    @patch('shorts_agent.editorial._codex_prefix', return_value=['codex.exe'])
    @patch('shorts_agent.editorial.subprocess.run')
    def test_a_different_primary_paper_is_rejected(self, run, _prefix):
        def complete(command, **_options):
            story = creative_story_fixture()
            different = 'https://arxiv.org/abs/2609.01235'
            story['source_url'] = different
            for evidence in story['evidence']:
                evidence['url'] = different
            destination = Path(command[command.index('--output-last-message') + 1])
            destination.write_text(json.dumps(story), encoding='utf-8')
            event = {'type': 'item.completed', 'item': {'type': 'web_search', 'query': different}}
            return subprocess.CompletedProcess(command, 0, json.dumps(event), '')

        run.side_effect = complete
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, 'different primary paper'):
                build_story(ITEM, Path(temporary))


def creative_story_fixture():
    story = directed_story_fixture()
    scene = story['scenes'][0]
    return {
        'title': '논문 하나의 질문을 자유롭게 쓴 제목',
        'source_url': story['source_url'],
        'evidence': story['evidence'],
        'youtube': story['youtube'],
        'creative': {'concept': '끊기지 않는 카메라',
                     'html': '<article data-shorts-layout><h1 data-shorts-title>연구'
                             '<span data-shorts-emphasis>결과</span></h1><section data-shorts-main>'
                             '<img data-shorts-mascot src="./mascot-gesture.webp"></section>'
                             '<div data-shorts-caption><span></span></div></article>', 'css': '',
                     'javascript': 'export function draw() {}'},
        'scenes': [{'kind': 'continuous', 'source_refs': [scene['source_ref']], 'hold': 4,
                    'speech': [{'text': '14.83%였어요.', 'spoken': '십사 점 팔삼 퍼센트였어요.'},
                               {'text': '지금까지 예측 논문이었습니다.', 'spoken': None}],
                    'stock': {'kind': 'none', 'query': '', 'terms': [], 'reason': '', 'focus_x': 50}}],
    }


if __name__ == '__main__':
    unittest.main()
