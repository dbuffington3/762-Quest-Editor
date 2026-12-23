"""Tests for the step editor.  python -I tests/test_edit.py   (about 2 minutes; the game is only read)"""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import qkcore, qkedit, qkfix, qkq, qkquests          # noqa: E402
from test_toolkit import Temp                # noqa: E402


def steps():
    return qkquests.query("SELECT id,text FROM phrase WHERE module='HardLife' AND kind='phrase' ORDER BY id")


class Blocks(Temp):
    def test_every_step_reads_into_blocks_and_back(self):
        for r in steps():
            header, body = qkedit.split_block(r['text'])
            nodes = qkedit.parse(body)
            out = qkedit.compose(header, nodes)
            self.assertEqual(qkedit.norm(out), qkedit.norm(r['text']), r['id'])
            self.assertEqual(qkedit.parse(qkedit.split_block(out)[1]), nodes, r['id'])

    def test_every_step_written_by_the_editor_compiles_as_written(self):
        written = {}
        for r in steps():
            header, body = qkedit.split_block(r['text'])
            written[r['id']] = qkedit.compose(header, qkedit.parse(body))
        top = qkfix.extract_phrases(decompile(os.path.join(qkcore.SRC, dict(qkcore.MODULES)['HardLife'])))
        self.fix('\n'.join(written[i] for i in sorted(top)) + '\n', 'all')
        result = qkfix.build_fixes('HardLife')
        self.assertEqual(result['warnings'], [])
        folder = os.path.join(qkfix.OUT, 'HardLife', 'patched', 'HardLife')
        if result['built']:
            built = qkfix.extract_phrases(decompile(folder))
            wrong = [i for i in top if qkedit.norm(built[i]) != qkedit.norm(written[i])]
            self.assertEqual(wrong, [])


def decompile(folder):
    return qkfix.Decompiler(qkcore.E1PModule.load(folder, lang='en')).decompile()


class Saving(Temp):
    def test_change_add_step_and_undo(self):
        s = qkedit.step(2613)
        line = next(n for n in s['nodes'] if n['k'] == 'say')
        line['text'] = 'A "new" line, with a quote.'
        fresh = qkedit.new_step()
        qkedit.save(fresh['pid'], fresh['nodes'])
        s['nodes'].insert(0, {'k': 'code', 'code': 'call Phrase^[-%d]()' % fresh['pid'], 'semi': True})
        qkedit.save(2613, s['nodes'])
        again = qkedit.step(2613)
        self.assertTrue(again['changed'])
        self.assertIn(line, again['nodes'])
        self.assertEqual(again['calls'][0]['pid'], fresh['pid'])
        self.assertEqual(qkedit.next_free(), fresh['pid'] + 1)
        qkedit.revert(2613)
        qkedit.revert(fresh['pid'])
        self.assertEqual(qkfix.fix_files(), [])

    def test_a_condition_typed_without_extra_brackets_is_accepted(self):
        s = qkedit.step(2613)
        s['nodes'].append({'k': 'if', 'cond': 'Flag^[16] == 1', 'body': [{'k': 'code', 'code': 'stop_chat', 'semi': True}],
                           'other': None, 'semi': True})
        qkedit.save(2613, s['nodes'])
        self.assertEqual(qkedit.step(2613)['nodes'][-1]['cond'], '(Flag^[16] == 1)')
        self.assertFalse(qkedit.only_adds_brackets('a && (b || c)', '((a && b) || c)'))

    def test_undo_brings_back_the_wording_the_step_had(self):
        block = qkedit.compose(*[(h, qkedit.parse(b)) for h, b in
                                 [qkedit.split_block(qkedit._original(2613)['text'])]][0])
        self.fix(block.replace('say("', 'say("Reworded. ') + '\n', 'text-HardLife-2613')
        s = qkedit.step(2613)
        s['nodes'].append({'k': 'code', 'code': 'stop_chat', 'semi': True})
        qkedit.save(2613, s['nodes'])
        qkedit.revert(2613)
        self.assertEqual([os.path.basename(p) for p in qkfix.fix_files()], ['text-HardLife-2613.e1plus'])
        self.assertIn('Reworded. ', str(qkedit.step(2613)['nodes']))

    def test_a_bad_save_leaves_the_fixes_as_they_were(self):
        s = qkedit.step(2613)
        for bad in ({'k': 'code', 'code': 'this is not script (', 'semi': True},
                    {'k': 'code', 'code': 'NoSuchThing[', 'semi': True}):
            with self.assertRaises(Exception):
                qkedit.save(2613, s['nodes'] + [bad])
            self.assertEqual(qkfix.fix_files(), [])

    def test_a_step_inside_a_location_block_can_be_saved(self):
        nested = next(r for r in steps() if r['id'] == 2612)
        self.assertTrue(nested)
        s = qkedit.step(2612)
        first = next(n for n in s['nodes'] if n['k'] == 'say') if any(n['k'] == 'say' for n in s['nodes']) else None
        s['nodes'].append({'k': 'code', 'code': 'stop_chat', 'semi': True})
        qkedit.save(2612, s['nodes'])
        self.assertEqual(qkedit.step(2612)['nodes'][-1]['code'], 'stop_chat')
        self.assertTrue(first is None or first in qkedit.step(2612)['nodes'])

    def test_a_step_knows_what_leads_to_it(self):
        self.assertIn(2605, [c['pid'] for c in qkedit.step(2613)['used_by']])

    def test_snippets_and_strids(self):
        self.assertTrue(any(h['k'] == 'code' for h in qkedit.snippets('ChangePlayerReputation')))
        self.assertGreater(len(qkq.strid(14)), 1)


if __name__ == '__main__':
    unittest.main()
