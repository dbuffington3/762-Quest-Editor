"""Tests for the quest database, save reader and text editing.  python -I tests/test_quests.py

Needs "qk.py build" to have run. Fixes, builds and notes go to a temporary folder; the game and saves are
only read.
"""
import json, os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import qkcore, qkfix, qkquests, qksave      # noqa: E402
from test_toolkit import Temp              # noqa: E402


class Database(unittest.TestCase):
    def test_quests_have_titles_and_content(self):
        q = qkquests.page('Tuner3Journalist')
        self.assertEqual(q['title'], 'Missing reporter')
        kinds = {t['kind'] for t in q['texts']}
        self.assertLessEqual({'journal', 'answer', 'reply', 'news'}, kinds)
        effects = [e for s in q['steps'] for e in s['effects']]
        self.assertIn('Your reputation with Sagrada +10', effects)
        self.assertIn('You get 3,000', effects)

    def test_base_game_lines_carry_their_strid(self):
        self.assertIn('"strid"', json.dumps(qkquests.page('Govern4Group')['talks']))

    def test_order_of_conversations(self):
        flow = qkquests.page('Quest03Sect')['flow']
        chain = [(f['label'], f['who']) for f in flow if f['label'].startswith(('Start', 'Step'))]
        self.assertEqual(chain, [('Start', 'Garcia Lopez'), ('Start', 'Marcelo Tron'), ('Step 1', 'Lope Fernandez'),
                                 ('Step 2', 'Father Theodor'), ('Step 3', 'Marco Pereira'), ('Step 4', 'Keini el Doublo')])
        careful = [f['cond'][0] for f in flow if f['label'] == 'Careful']
        self.assertIn('The quest fails if the person who gave you the quest dies', careful)

    def test_what_it_takes_to_be_offered(self):
        offer = qkquests.page('Agency2Sniper')['offers'][0]
        self.assertEqual(offer['who'], 'Maria Fernandes')     # in-game name
        need = ' | '.join(offer['need'])
        self.assertIn('finished "Agency: Protection"', need)
        self.assertIn('marksmanship', need)
        self.assertIn('you carry at least 10,000 eldo', offer['accept'])

    def test_conversation_is_a_dialogue(self):
        talk = qkquests.page('Agency2Sniper')['talks'][0]
        opener = next(o for o in talk['openers'] if o['stage'] == 'Getting the job')
        self.assertEqual(opener['text'], 'Do you have any tasks for me?')
        shape = [n['t'] for n in opener['then']]
        self.assertEqual(shape[:4], ['say', 'choice', 'say', 'choice'])
        self.assertEqual(opener['then'][1]['options'][0]['text'], 'What is it?')
        self.assertIn('terrorizes a fort', opener['then'][2]['text'])
        self.assertEqual(opener['then'][-1]['t'], 'do')

    def test_real_names_roles_and_places(self):
        cast = {p['name']: p for p in qkquests.page('Quest03Sect')['persons']}
        self.assertEqual(cast['Garcia Lopez']['role'], 'Alcalde')
        self.assertIn('Campecino', cast['Garcia Lopez']['place'])
        self.assertTrue(qkquests.search('arturo seuta'))

    def test_one_page_per_title(self):
        rows = qkquests.query('SELECT title,module,COUNT(*) n FROM quest GROUP BY title,module HAVING n>1')
        self.assertEqual(rows, [])
        headings = [s['heading'] for s in qkquests.page('Local15Helicopter')['steps']]
        self.assertTrue(any(h.startswith('Part 2:') for h in headings))

    def test_search_uses_every_word(self):
        self.assertIn('Tuner3Journalist', qkquests.search('salvare reporter'))
        self.assertEqual(qkquests.search('salvare zzzznotthere'), [])

    def test_wording_is_readable(self):
        self.assertEqual(qkquests.words('IgnasioAnberto'), 'Ignasio Anberto')
        self.assertEqual(qkquests.trigger('(event_id("T2") + 168)', None, ''), 'After 7 days')


class Journal(unittest.TestCase):
    RECORDS = (b'junk START_JOURNAL_RECORDS  8 ~A town~1 ~Nice.~~Day 1, 10:00~65537 ~Open one~2 ~First.~~Day 2, 11:00~'
               b'Second.~~Day 3, 12:00~131073 ~Done one~1 ~Over.~~Day 4, 13:00~196609 ~Lost one~1 ~Bad.~~Day 5, 14:00~')

    def test_states_and_entries(self):
        got = qksave.journal(self.RECORDS)
        self.assertEqual([(r['title'], r['state'], len(r['entries'])) for r in got],
                         [('Open one', 'active', 2), ('Done one', 'done', 1), ('Lost one', 'failed', 1)])
        self.assertEqual(got[0]['entries'][1], {'text': 'Second.', 'day': 3, 'time': '12:00'})
        self.assertEqual(qksave.journal(b'no journal here'), [])

    def test_newest_save_opens_and_is_not_changed(self):
        found = qksave.saves()
        if not found:
            self.skipTest('no saves')
        before = os.stat(found[0])
        self.assertTrue(qksave.read()['quests'])
        after = os.stat(found[0])
        self.assertEqual((before.st_size, before.st_mtime), (after.st_size, after.st_mtime))


class Editing(Temp):
    def line(self, quest, text):
        return next(t for t in qkquests.page(quest)['texts'] if t['text'] == text)

    def test_edit_builds_and_restore_removes_it(self):
        t = self.line('Tuner3Journalist', 'Investigation failed.')
        new = 'It "went cold" \\ nothing more.\nSecond line.'
        self.assertTrue(qkquests.edit_text(t['tid'], new)['saved'])
        self.assertEqual(self.line('Tuner3Journalist', 'Investigation failed.')['changed_to'], new)
        built = qkcore.E1PModule.load(os.path.join(qkfix.OUT, 'HardLife', 'patched', 'HardLife'), lang='en')
        phrase = qkfix.extract_phrases(qkfix.Decompiler(built).decompile())[t['pid']]
        self.assertIn('went cold', phrase)
        self.assertTrue(qkquests.edit_text(t['tid'], 'Investigation failed.')['restored'])
        self.assertEqual(qkfix.fix_files(), [])

    def test_reply_inside_a_location_block_can_be_reworded(self):
        t = self.line('Player17Fortress', 'Got it! Got it! Don\'t shoot!')
        self.assertIn(t['pid'], qkfix.nested_phrases(qkfix.Decompiler(qkcore.load_module('HardLife')).decompile()))
        qkquests.set_wording('HardLife', {t['pid']: {t['text']: 'Do not shoot, I give up!'}})
        built = qkcore.E1PModule.load(os.path.join(qkfix.OUT, 'HardLife', 'patched', 'HardLife'), lang='en')
        source = qkfix.Decompiler(built).decompile()
        start, end, _ = qkfix.nested_phrases(source)[t['pid']]
        self.assertIn('I give up!', source[start:end])
        qkquests.restore_wording('Player17Fortress')
        self.assertEqual(qkfix.fix_files(), [])

    def test_unrepresentable_text_is_refused_and_nothing_is_left(self):
        t = self.line('Tuner3Journalist', 'Investigation failed.')
        with self.assertRaises(ValueError):
            qkquests.edit_text(t['tid'], '\u4e2d')
        self.assertEqual(qkfix.fix_files(), [])

    def test_base_game_and_empty_text_are_refused(self):
        base = qkquests.query('SELECT tid FROM quest_text WHERE editable=0 LIMIT 1')[0]['tid']
        for tid, text in ((base, 'x'), (self.line('Tuner3Journalist', 'Investigation failed.')['tid'], '  ')):
            with self.assertRaises(ValueError):
                qkquests.edit_text(tid, text)


class Notes(Temp):
    def test_save_and_clear(self):
        with mock.patch.object(qkquests, 'NOTES', os.path.join(self.tmp, 'n.db')):
            qkquests.save_note('X', 'broken after patch', 'broken')
            self.assertEqual(qkquests.all_notes()['X']['flag'], 'broken')
            qkquests.save_note('X', '', '')
            self.assertEqual(qkquests.all_notes(), {})
            with self.assertRaises(ValueError):
                qkquests.save_note('X', 'y', 'nonsense')


if __name__ == '__main__':
    unittest.main(verbosity=2)
