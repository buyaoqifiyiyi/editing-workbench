"""Focused regression tests for a verified native FilmCraft subtitle delivery."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from openedit_engine.api import RUNTIME

SCRIPTS = str(RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import filmcraft_caption_export as delivery


def track(track_id, text=None):
    return {'id': track_id, 'name': '同名', 'language': 'zh-CN', 'captions': [] if text is None else [
        {'start': 1, 'end': 2, 'text': text},
    ]}


class FilmCraftCaptionExportTests(unittest.TestCase):
    def test_select_tracks_by_numeric_id_even_with_duplicate_names(self):
        available = [track(10, '第一轨'), track(11), track(12, '第二轨')]
        self.assertEqual(delivery._select_tracks(available, None), [available[0], available[2]])
        self.assertEqual(delivery._select_tracks(available, [12, 10]), [available[2], available[0]])
        for selection, error in (([11], 'empty'), ([13], 'absent'), ([10, 10], 'only once'), ([True], 'positive integer')):
            with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, error):
                delivery._select_tracks(available, selection)

    def test_visible_text_comparison_preserves_lines_and_chinese(self):
        first = track(1, '中文 &amp; <b>重点</b>\n\n第二行')['captions']
        second = track(1, '中文 & 重点\n第二行')['captions']
        self.assertEqual(delivery._cue_content(first), delivery._cue_content(second))
        second[0]['text'] = '中文 & 重点 第二行'
        self.assertNotEqual(delivery._cue_content(first), delivery._cue_content(second))

    def test_readback_rejects_frame_drift(self):
        original = track(10, '对时')
        shifted = track(11, '对时')
        shifted['captions'][0]['start'] += 1
        rate = {'num': 30000, 'den': 1001}
        reader = Mock()
        reader.call_tool.side_effect = [{}, {}, {'settings': {'frame_rate': rate}}, {'track': 11}, {'tracks': [shifted]}]
        session = Mock()
        session.__enter__ = Mock(return_value=reader)
        session.__exit__ = Mock(return_value=False)
        with patch.object(delivery.craft_rpc, 'CraftMcpClient', return_value=session):
            with self.assertRaisesRegex(ValueError, 'frame timing of subtitle track 10'):
                delivery._verify_exports('filmcraft', Path('data'), rate, [(Path('track-10.srt'), 'srt', original, {})])

    def test_staged_delivery_respects_existing_output_and_cleans_failed_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'track-10.srt'
            source.write_bytes(b'fixture')
            existing = root / 'existing'
            existing.mkdir()
            keep = existing / source.name
            keep.write_bytes(b'user-content')
            with self.assertRaises(FileExistsError):
                delivery._publish([source], existing)
            self.assertEqual(keep.read_bytes(), b'user-content')
            output = root / 'failed'
            with patch.object(delivery.shutil, 'copyfileobj', side_effect=OSError('disk write failed')):
                with self.assertRaisesRegex(OSError, 'disk write failed'):
                    delivery._publish([source], output)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
