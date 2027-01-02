"""Same-sense input variants, correlated lexical anchors and sense boundaries."""
from copy import deepcopy
import json
from test_cooker import DatabaseFixture,fixture_db,HERE
from keykey_model.readings import Lexicon,query_for_reading
from keykey_model.reading_families import ReadingFamilies,validate_policy


def q(sound):return ''.join(query_for_reading(s) for s in sound.split())


class ReadingFamilyTest(DatabaseFixture):
    def setUp(self):
        super().setUp()
        self.policy=json.loads((HERE/'rules/bigram-readings.json').read_text())
        self.review=json.loads((HERE/'rules/training-readings.json').read_text())
        aliases=json.loads((HERE/'rules/reading-aliases.json').read_text())
        words={'記得':['ㄐㄧˋ ㄉㄜˊ','ㄐㄧˋ ㄉㄜ˙'],
               '我們':['ㄨㄛˇ ㄇㄣˊ','ㄨㄛˇ ㄇㄣ˙'],
               '什麼':['ㄕㄜˊ ㄇㄛ˙','ㄕㄣˊ ㄇㄜ˙'],
               '重重':['ㄔㄨㄥˊ ㄔㄨㄥˊ','ㄓㄨㄥˋ ㄓㄨㄥˋ'],
               '好好':['ㄏㄠˇ ㄏㄠˇ','ㄏㄠˋ ㄏㄠˋ','ㄏㄠˇ ㄏㄠ˙'],
               '東西':['ㄉㄨㄥ ㄒㄧ','ㄉㄨㄥ ㄒㄧ˙'],
               '倒下':['ㄉㄠˇ ㄒㄧㄚˋ','ㄉㄠˋ ㄒㄧㄚˋ'],
               '和平':['ㄏㄜˊ ㄆㄧㄥˊ'],'和麵':['ㄏㄨㄛˋ ㄇㄧㄢˋ'],
               '嗎啡':['ㄇㄚˇ ㄈㄟ'],'酒吧':['ㄐㄧㄡˇ ㄅㄚ']}
        extras={'和':['ㄏㄢˋ','ㄏㄜˊ','ㄏㄨㄛˋ'],'嗎':['ㄇㄚˊ','ㄇㄚˇ','ㄇㄚ˙'],
                '啊':['ㄚ','ㄚ˙','ㄛ'],'三':['ㄙㄢ','ㄙㄢˋ'],'弟':['ㄉㄧˋ','ㄊㄧˋ'],
                '一':['ㄧ','ㄧˊ','ㄧˋ'],'不':['ㄅㄨˋ','ㄅㄨˊ','ㄈㄡˇ']}
        rows={};exact={}
        for word,sounds in words.items():
            exact[word]={q(sound):'source' for sound in sounds}
            for query in exact[word]:
                rows[query,word]=-1
                for i,char in enumerate(word):rows.setdefault((query[2*i:2*i+2],char),-4)
        for char,sounds in extras.items():
            for sound in sounds:rows.setdefault((q(sound),char),-4)
        with fixture_db(self.base) as db:
            db.execute('DELETE FROM unigrams')
            db.executemany('INSERT INTO unigrams VALUES(?,?,?,0)',[(query,w,p) for (query,w),p in rows.items()])
        lex=Lexicon(self.base,reading_frequencies=None,overrides=None)
        self.family=ReadingFamilies(lex,exact,aliases,self.policy,self.review)

    def test_explicit_complete_variant_survives_across_gpt_token_boundary(self):
        f=self.family;f.observe_tokens(['記','得'],[q('ㄐㄧˋ'),q('ㄉㄜˊ')],True,True)
        self.assertTrue(f.matches('記','得',q('ㄐㄧˋ'),q('ㄉㄜ˙')))
        self.assertFalse(f.matches('記','得',q('ㄐㄧˋ'),q('ㄉㄟˇ')))
        self.assertFalse(f.matches('別','得',q('ㄐㄧˋ'),q('ㄉㄜ˙')))

    def test_complete_lexical_alternatives_stay_correlated(self):
        f=self.family;f.observe_tokens(['什','麼'],[q('ㄕㄜˊ'),q('ㄇㄛ˙')],True,True)
        self.assertTrue(f.matches('什','麼',q('ㄕㄣˊ'),q('ㄇㄜ˙')))
        self.assertFalse(f.matches('什','麼',q('ㄕㄣˊ'),q('ㄇㄛ˙')))
        self.assertFalse(f.matches('什','麼',q('ㄕㄜˊ'),q('ㄇㄜ˙')))

    def test_two_independent_complete_families_can_use_either_input_style(self):
        f=self.family
        f.observe_tokens(['我們','記得'],[q('ㄨㄛˇ ㄇㄣˊ'),q('ㄐㄧˋ ㄉㄜˊ')],True,True)
        for a in ['ㄨㄛˇ ㄇㄣˊ','ㄨㄛˇ ㄇㄣ˙']:
            for b in ['ㄐㄧˋ ㄉㄜˊ','ㄐㄧˋ ㄉㄜ˙']:self.assertTrue(f.matches('我們','記得',q(a),q(b)))
        self.assertFalse(f.matches('我們','記得',q('ㄨㄛˇ ㄇㄣ'),q('ㄐㄧˋ ㄉㄜ˙')))

    def test_distinct_full_tones_do_not_merge_or_bridge_through_neutral(self):
        self.assertEqual(self.family.source_variants('重重',q('ㄔㄨㄥˊ ㄔㄨㄥˊ')),(q('ㄔㄨㄥˊ ㄔㄨㄥˊ'),))
        self.assertEqual(self.family.source_variants('好好',q('ㄏㄠˇ ㄏㄠˇ')),(q('ㄏㄠˇ ㄏㄠˇ'),))
        self.assertEqual(self.family.source_variants('東西',q('ㄉㄨㄥ ㄒㄧ')),(q('ㄉㄨㄥ ㄒㄧ'),))

    def test_scoring_alias_alone_does_not_prove_the_same_lexical_sense(self):
        self.assertEqual(self.family.alias(q('ㄉㄠˇ')),self.family.alias(q('ㄉㄠˋ')))
        self.assertEqual(self.family.source_variants('倒下',q('ㄉㄠˇ ㄒㄧㄚˋ')),(q('ㄉㄠˇ ㄒㄧㄚˋ'),))

    def test_conjunction_trigger_does_not_license_other_senses(self):
        f=self.family
        f.observe_tokens(['和','三弟'],[q('ㄏㄢˋ'),q('ㄙㄢ ㄉㄧˋ')],True,True)
        self.assertTrue(f.matches('和','三弟',q('ㄏㄜˊ'),q('ㄙㄢ ㄉㄧˋ')))
        self.assertFalse(f.matches('和','三弟',q('ㄏㄨㄛˋ'),q('ㄙㄢ ㄉㄧˋ')))
        self.assertFalse(f.matches('和','三弟',q('ㄏㄜˊ'),q('ㄙㄢˋ ㄊㄧˋ')))
        f.observe_tokens(['和','平'],[q('ㄏㄜˊ'),q('ㄆㄧㄥˊ')],True,True)
        self.assertFalse(f.matches('和','平',q('ㄏㄢˋ'),q('ㄆㄧㄥˊ')))
        f.observe_tokens(['和','麵'],[q('ㄏㄨㄛˋ'),q('ㄇㄧㄢˋ')],True,True)
        self.assertFalse(f.matches('和','麵',q('ㄏㄜˊ'),q('ㄇㄧㄢˋ')))

    def test_reviewed_sense_anchor_cannot_take_half_of_another_lexical_word(self):
        f=self.family
        f.observe_tokens(['我','和','平'],[q('ㄨㄛˇ'),q('ㄏㄜˊ'),q('ㄆㄧㄥˊ')],True,True)
        self.assertFalse(f.matches('我','和',q('ㄨㄛˇ'),q('ㄏㄢˋ')))
        f.observe_tokens(['我','和','三弟'],[q('ㄨㄛˇ'),q('ㄏㄜˊ'),q('ㄙㄢ ㄉㄧˋ')],True,True)
        self.assertTrue(f.matches('我','和',q('ㄨㄛˇ'),q('ㄏㄢˋ')))

    def test_terminal_particle_does_not_change_a_lexical_drug_or_place(self):
        f=self.family;f.observe_tokens(['嗎'],[q('ㄇㄚˊ')],True,True)
        self.assertTrue(f.matches('','嗎','!',q('ㄇㄚ˙')))
        self.assertFalse(f.matches('','嗎','!',q('ㄇㄚˇ')))
        other=self.family.__class__(f.lexicon,f.exact,f.aliases,f.policy,f.review)
        other.observe_tokens(['嗎','啡'],[q('ㄇㄚˇ'),q('ㄈㄟ')],True,True)
        self.assertFalse(other.matches('嗎','啡',q('ㄇㄚ˙'),q('ㄈㄟ')))
        other.observe_tokens(['酒吧'],[q('ㄐㄧㄡˇ ㄅㄚ')],True,True)
        self.assertFalse(other.matches('','酒吧','!',q('ㄐㄧㄡˇ ㄅㄚ˙')))

    def test_repeated_interjection_does_not_make_independent_character_products(self):
        f=self.family;f.observe_tokens(['啊啊啊'],[q('ㄚ˙ ㄚ˙ ㄚ˙')],True,True)
        self.assertTrue(f.matches('','啊啊啊','!',q('ㄚ ㄚ ㄚ')))
        self.assertFalse(f.matches('','啊啊啊','!',q('ㄚ ㄚ˙ ㄚ')))
        self.assertFalse(f.matches('','啊啊啊','!',q('ㄛ ㄛ ㄛ')))

    def test_counted_sources_use_the_same_complete_lexical_family(self):
        f=self.family;f.observe_counted_pair('記','得',q('ㄐㄧˋ'),q('ㄉㄜˊ'),{})
        self.assertTrue(f.matches('記','得',q('ㄐㄧˋ'),q('ㄉㄜ˙')))

    def test_sandhi_does_not_restore_historical_reading(self):
        f=self.family;f.observe_tokens(['一','不'],[q('ㄧ'),q('ㄅㄨˋ')],True,True)
        self.assertTrue(f.matches('一','不',q('ㄧˊ'),q('ㄅㄨˊ')))
        self.assertFalse(f.matches('一','不',q('ㄧˊ'),q('ㄈㄡˇ')))

    def test_unreviewed_sense_family_is_rejected(self):
        policy=deepcopy(self.policy);policy['grammar']['sense_roles'][0]['input_readings'].append('ㄏㄨㄛˋ')
        with self.assertRaisesRegex(ValueError,'existing reviewed'):validate_policy(policy,self.review)
        policy=deepcopy(self.policy);policy['schema']=100
        with self.assertRaisesRegex(ValueError,'Invalid sense-family'):validate_policy(policy,self.review)
