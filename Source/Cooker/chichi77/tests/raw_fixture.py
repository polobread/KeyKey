"""Small original-source fixture shared by lexical behavior tests."""
from pathlib import Path
import hashlib,json
from keykey_model.raw_lexicon import read_sources
from keykey_model.lexical_sources import prepare
HERE=Path(__file__).resolve().parents[1]
def setup_sources(case,filename='phrase.general.tsv',phase='auto'):
    root=case.root
    counts=root/'counts.occ';counts.write_text('甲 10\n乙 10\n')
    mapping=root/'mapping.txt';mapping.write_text('甲 ㄐㄧㄚˇ\n乙 ㄧˇ\n')
    cin=root/'source.cin'
    cin.write_text('%keyname begin\na ㄐ\nb ㄧ\nc ㄚ\nd ˇ\n%keyname end\n%chardef begin\nabcd 甲\nbd 乙\n%chardef end\n')
    source=root/filename;source.write_text('詞\t詞頻\t注音\t分類\n丙丁\t100\tㄅㄧㄥˇ ㄉㄧㄥ\t一般\n')
    aliases=root/'aliases.tsv';aliases.write_text('source_word\tword\treading\treason\n')
    search=root/'search.txt';search.write_text('')
    search_readings=root/'search-readings.tsv';search_readings.write_text('word\treading\treason\n')
    input_readings=root/'input-readings.tsv';input_readings.write_text('詞\t注音\n')
    common=root/'common.tsv';common.write_text('word\ttarget_count\treading\tsource_count\tcompetitor\tcompetitor_count\treason\n')
    phrase=root/'phrase.tsv'
    phrase.write_text('word\ttarget_count\treading\ttraining_occurrences\ttraining_documents\treason\tstage\taction\n甲乙\t6\tㄐㄧㄚˇ ㄧˇ\t1\t1\tfixture floor\tpre-training\tadd\n')
    selection=root/'selection.tsv';selection.write_text('reviewed fixture\n')
    from keykey_model.readings import query_for_reading
    q=query_for_reading('ㄐㄧㄚˇ')
    weights=root/'weights.json';weights.write_text(json.dumps({'format':1,'unigram_total_count':1000,'selection_sha256':hashlib.sha256(selection.read_bytes()).hexdigest(),'unigrams':[{'key':[q,'甲'],'before':None,'after':[-2,0]}],'bigrams':[{'key':['! '+q,'','甲'],'before':None,'after':[-2]}]}))
    case.env.seed=case.base;case.env.artifacts={};case.env.training_groups=[]
    case.env.config={'raw_lexicon':{'counts':str(counts),'mappings':str(mapping),'cin':str(cin),'supplements':[],'search_source':str(search),'search_overrides':str(search_readings),'common_supplement':str(common),'phrase_supplement':str(phrase),'reading_overrides':str(input_readings),'reviewed_weights':str(weights),'reviewed_selection':str(selection)},'lexicon_sources':[{'path':str(source),'phase':phase}],'lexicon_overrides':str(aliases)}
    case.env.rules['lexicon']=json.loads((HERE/'rules/lexicon.json').read_text())
    case.env.rules['unigram']=json.loads((HERE/'rules/unigram.json').read_text())
    read_sources(case.env)
    return prepare,source
