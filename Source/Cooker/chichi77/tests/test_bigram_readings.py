"""Paired reading evidence, lexical context and unchanged Unigram fallback."""
from collections import defaultdict
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from test_cooker import DatabaseFixture, fixture_db, HERE
from keykey_model.bigram import build
from keykey_model.bigram_readings import collect, observe_runs, restrict, frame_projection
from keykey_model.corpus import parse_cut
from keykey_model.readings import query_for_reading


class PairedProjectionTest(unittest.TestCase):
    def test_pair_observations_do_not_cross_independent_contexts(self):
        runs,_=parse_cut('甲 乙。')
        def resolve(word,preferred):return preferred,'context'
        first=[row[0] for row in observe_runs(runs,lambda text:'aabb',resolve) if row[0]]
        second=[row[0] for row in observe_runs(runs,lambda text:'ccdd',resolve) if row[0]]
        pairs={(a,b,qa,qb) for a,b,qa,qb in first+second if a and b}
        self.assertEqual(pairs,{('甲','乙','aa','bb'),('甲','乙','cc','dd')})
        self.assertNotIn(('甲','乙','aa','dd'),pairs)

    def test_unresolved_tokens_never_create_bridges_or_fake_sentence_edges(self):
        runs,_=parse_cut('甲 乙 丙 丁。')
        def resolve(word,preferred):
            return (None,'unknown') if word in '甲丙' else (preferred,'context')
        rows=list(observe_runs(runs,lambda text:'aabbccdd',resolve))
        self.assertEqual([x[0] for x in rows if x[0]],[('丁','','dd','$')])
        runs,_=parse_cut('乙 甲。')
        self.assertEqual([x[0] for x in observe_runs(runs,lambda text:'bbaa',resolve) if x[0]],
                         [('', '乙','!','bb')])

    def test_marked_name_boundaries_do_not_join_or_create_sentence_edges(self):
        runs,_=parse_cut('甲〖姓名〗乙。')
        rows=[x[0] for x in observe_runs(runs,lambda text:'aa',lambda w,q:(q,'context')) if x[0]]
        self.assertEqual(rows,[('', '甲','!','aa'),('乙','','aa','$')])


class ReadingGateTest(DatabaseFixture):
    def policy(self):
        self.env.rules={'numbers':json.loads((HERE/'rules/numbers.json').read_text()),
                        'geography':{'names':[],'full_pattern':'(?!)','suffix_pattern':'(?!)','minimum_suffix_length':4}}
        self.env.config={'bigram':{'prior':1000.0,'count_cap':1}}
        self.env.pairs={('','甲'):1,('甲','乙'):1,('乙',''):1}

    def test_conditional_gate_keeps_unigram_scores_readings_and_backoff(self):
        self.policy()
        with fixture_db(self.base) as db:
            db.executemany('INSERT INTO unigrams VALUES(?,?,?,0)',[('dd','甲',-2),('ee','乙',-2)])
        observed={('','甲'):{('!','aa')},('甲','乙'):{('aa','bb'),('dd','ee')},('乙',''):{('bb','$')}}
        with patch('keykey_model.bigram_readings.collect',return_value=(observed,{})):
            build(self.env);result=restrict(self.env)
        with fixture_db(self.env.current) as db:
            kept=set(db.execute('SELECT qstring FROM bigrams WHERE previous="甲" AND current="乙"'))
            self.assertEqual(kept,{('aa bb',),('dd ee',)})
            unigrams=db.execute('SELECT qstring,current,probability FROM unigrams ORDER BY rowid').fetchall()
            backoff=db.execute('SELECT backoff FROM unigrams WHERE current="甲"').fetchone()[0]
        with fixture_db(self.base) as db:
            self.assertEqual(unigrams,db.execute('SELECT qstring,current,probability FROM unigrams ORDER BY rowid').fetchall())
        import math
        self.assertEqual(backoff,math.log10(1000/1001))
        self.assertEqual(result['removed_rows'],4)

    def test_existing_reviewed_correction_precondition_is_retained_and_logged(self):
        self.policy()
        with fixture_db(self.base) as db:db.execute('INSERT INTO unigrams VALUES("dd","甲",-2,0)')
        self.env.correction_rules=[{'phase':'post-training','action':'set-bigram','qstring':'dd bb','previous':'甲','current':'乙'}]
        with patch('keykey_model.bigram_readings.collect',return_value=({},{})):
            build(self.env);result=restrict(self.env)
        with fixture_db(self.env.current) as db:
            self.assertTrue(db.execute('SELECT 1 FROM bigrams WHERE qstring="dd bb"').fetchone())
        self.assertEqual(result['retained_by_reason']['existing_reviewed_rows'],1)

    def test_unresolved_projection_preserves_existing_text_pair_instead_of_deleting_it(self):
        self.policy()
        with fixture_db(self.base) as db:db.execute('INSERT INTO unigrams VALUES("dd","甲",-2,0)')
        build(self.env)
        with fixture_db(self.env.current) as db:before=db.execute('SELECT * FROM bigrams ORDER BY rowid').fetchall()
        with patch('keykey_model.bigram_readings.collect',return_value=({},{})):
            result=restrict(self.env)
        with fixture_db(self.env.current) as db:self.assertEqual(before,db.execute('SELECT * FROM bigrams ORDER BY rowid').fetchall())
        self.assertEqual(result['removed_rows'],0)
        self.assertEqual(result['text_pairs_without_retained_reading'],0)
        self.assertEqual(result['unresolved_preserved_text_pairs'],2)

    def test_dictionary_phrase_selects_polyphonic_reading_across_gpt_boundary(self):
        q=lambda value:query_for_reading(value)
        yin,hang,xing,zou=map(q,['ㄧㄣˊ','ㄏㄤˊ','ㄒㄧㄥˊ','ㄗㄡˇ'])
        with fixture_db(self.base) as db:
            db.execute('DELETE FROM unigrams')
            db.executemany('INSERT INTO unigrams VALUES(?,?,?,0)',
                [(yin,'銀',-2),(hang,'行',-3),(xing,'行',-2),(zou,'走',-2),
                 (yin+hang,'銀行',-1),(xing+zou,'行走',-1)])
        cfg=self.root/'mappings.txt';cfg.write_text('銀行 ㄧㄣˊ ㄏㄤˊ\n行走 ㄒㄧㄥˊ ㄗㄡˇ\n')
        overrides=self.root/'overrides.tsv';overrides.write_text('詞\t注音\n')
        self.env.config={'raw_lexicon':{'mappings':str(cfg),'reading_overrides':str(overrides)},'lexicon_sources':[]}
        self.env.rules={'training_readings':json.loads((HERE/'rules/training-readings.json').read_text()),
                        'unigram':{'training':{'maximum_path_options':8}}}
        self.env.bigram_reading_reference=self.base
        self.env.generated_reading_frequency_count=0
        self.env.training_articles=[{'id':'one','cut':'銀 行 行 走。'}]
        readings={'銀':[(yin,.01)],'行':[(hang,.001),(xing,.01)],'走':[(zou,.01)]}
        allowed,result=collect(self.env,readings,lambda word:False)
        self.assertEqual(allowed['銀','行'],{(yin,hang)})
        self.assertEqual(allowed['行','行'],{(hang,xing)})
        self.assertEqual(allowed['行','走'],{(xing,zou)})
        self.assertEqual(result['deferred_token_observations'],0)


class ProductiveFrameTest(unittest.TestCase):
    def fixture(self):
        q=lambda text:''.join(query_for_reading(s) for s in text.split())
        stem=q('ㄓㄨㄥˋ');other=q('ㄔㄨㄥˊ');negative=q('ㄅㄨˋ')
        correct=stem+negative+stem;preferred=other+negative+other
        anchor=q('ㄏㄣˇ')+stem
        return preferred,correct,{'很重':[(anchor,-2)]},{'很重':{anchor:'source'}},

    def test_degree_source_resolves_reduplicative_sense_without_word_override(self):
        preferred,correct,lexicon,exact=self.fixture()
        readings={'重不重':[(preferred,.1),(correct,.1)]}
        result=frame_projection('重不重',preferred,lexicon,exact,readings,
                                {'reduplicative_negative':'不','degree_prefixes':['很','太']})
        self.assertEqual(result,(correct,True))
        self.assertNotIn('重不重',exact)

    def test_ambiguous_frame_or_complete_lexical_source_is_not_overridden(self):
        preferred,correct,lexicon,exact=self.fixture();readings={'重不重':[(preferred,.1),(correct,.1)]}
        policy={'reduplicative_negative':'不','degree_prefixes':['很']}
        exact['重不重']={preferred:'source'}
        self.assertEqual(frame_projection('重不重',preferred,lexicon,exact,readings,policy),(preferred,False))
        del exact['重不重']
        other=query_for_reading('ㄏㄣˇ')+query_for_reading('ㄔㄨㄥˊ')
        lexicon['很重'].append((other,-3));exact['很重'][other]='source'
        self.assertEqual(frame_projection('重不重',preferred,lexicon,exact,readings,policy),(preferred,False))

    def test_frame_cannot_create_missing_unigram_reading(self):
        preferred,correct,lexicon,exact=self.fixture()
        self.assertEqual(frame_projection('重不重',preferred,lexicon,exact,{'重不重':[(preferred,.1)]},
            {'reduplicative_negative':'不','degree_prefixes':['很']}),(preferred,False))


if __name__=='__main__':unittest.main()
