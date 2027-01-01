"""Retained model rules; original Chui-Ping Cheng MIT code, modular Python port."""
from __future__ import annotations
from collections import Counter,defaultdict
import math,statistics
from .frozen_paths import FrozenModel
from .evidence import training_support
def calibrated_candidates(base, preferred, new_forms, pool, rules, source_words_set,
                          model_words, existing_pairs, existing_mass, count_one, env):
    config = rules['calibration']
    if config['new_bigram_rows'] != 0:
        raise ValueError('This experiment only permits new Unigrams')
    reference = FrozenModel(base, env.aliases)
    roots = {form: a['root'] for a in rules['actions'] for form in a['forms']}
    form_gains, compound_gains = [], []
    for form, root in roots.items():
        suffix = form[len(root):]
        if form == root or root not in preferred or suffix not in preferred or form not in preferred:
            continue
        rq, rp, rb = preferred[root]
        sq, sp, _ = preferred[suffix]
        current = reference.word_score(rq+sq, form)
        if current is not None:
            form_gains.append(current-rp-sp-rb)
    for row in pool.values():
        left, right = row['previous'], row['current']
        ql, qr = row['qstring'].split(' ')
        complete = reference.word_score(ql+qr, left+right)
        if complete is not None and row['rule'] == 'typed-object':
            compound_gains.append(complete-preferred[left][1]-preferred[right][1]-preferred[left][2])
    def estimate(values, policy):
        positive = sorted(x for x in values if x > 0)
        if not positive:
            raise ValueError('No existing calibration evidence')
        raw = statistics.median(positive)
        value = max(policy['minimum'], min(policy['maximum'], raw))
        return value, {'samples':len(values), 'positive_samples':len(positive),
                       'positive_median':raw, 'chosen_log10_bonus':value}
    form_bonus, form_evidence = estimate(form_gains, config['form_bonus'])
    compound_bonus, compound_evidence = estimate(compound_gains, config['compound_bonus'])
    lexical_words = {w for values in reference.words.values() for w,p,b in values
                     if 2 <= len(w) <= config['full_unigram_maximum_characters']}
    support, training_sources, lexical_support = training_support(pool, lexical_words | set(new_forms), env)
    # Only attested lexical continuations protect a path; enumerated validation
    # sentences and article errors are never read by the generator.
    continuations = defaultdict(list)
    for q, values in reference.words.items():
        for word, probability, backoff in values:
            if (len(q) != 2*len(word) or len(word) < 2 or
                lexical_support[word] < config['continuation_minimum_documents']):
                continue
            for end in range(1, len(word)):
                continuations[q[:2*end]].append((q, word))
    for q in continuations:
        continuations[q] = sorted(set(continuations[q]))
    collision_cap = {}
    def protect(query, word, score):
        old = [p for w,p,b in reference.words.get(query, ()) if w != word]
        if old:
            ceiling = min(old)-config['existing_homophone_log10_gap']
            collision_cap[word] = ceiling
            return min(score, ceiling)
        return score
    def confidence_ceiling(documents):
        equivalent_count = min(config['maximum_new_unigram_equivalent_count'],
                               config['unattested_equivalent_count']*(1+documents))
        return count_one + math.log10(equivalent_count)
    unigrams = {}
    for form,row in sorted(new_forms.items()):
        root = row['root']; suffix = form[len(root):]
        documents = lexical_support[form]
        rp,rb = preferred[root][1:];sp = preferred[suffix][1]
        score = protect(row['qstring'],form,min(confidence_ceiling(documents),rp+sp+rb+form_bonus))
        row.update(probability=score,route='action-form-dependency',training_documents=documents)
        unigrams[form] = row
        preferred[form] = (row['qstring'],score,0.0)
    def semantic_component(left, root):
        own = preferred[left][1];suffix = left[len(root):]
        if left != root and suffix in preferred:
            rp,rb = preferred[root][1:];sp = preferred[suffix][1]
            return max(own,rp+sp+rb+form_bonus)
        return own
    margin = config['minimum_path_log10_margin']
    decisions, guards = Counter(), []
    def continuation_limit(ql,qr,left,right,query,surface):
        ceiling=float('inf');checked=0;strongest=None
        # Compare whole equal-reading strings where an attested longer word
        # starts at this semantic boundary and has a different prefix.
        for cq,word in continuations.get(qr,()):
            if word.startswith(right):
                continue
            context = ql+cq
            if len(context)//2>config['continuation_window_syllables']:
                continue
            original = reference.path(context)
            if original['text'][len(left):len(left)+len(word)] != word:
                continue
            tail = reference.forced_prefix_tail(context,query,surface)
            limit = original['score']-tail-margin
            checked+=1
            if limit<ceiling:
                ceiling=limit;strongest={'word':word,'query':context,
                    'baseline_text':original['text'],'baseline_log10':original['score'],
                    'forced_tail_log10':tail,'ceiling_log10':limit,
                    'training_documents':lexical_support[word]}
        return ceiling,checked,strongest
    raw_scores={w:r['probability'] for w,r in unigrams.items()}
    word_ceilings={}
    for form,entry in sorted(unigrams.items()):
        root=entry['root'];suffix=form[len(root):]
        query=entry['qstring'];ql=query[:2*len(root)];qr=query[2*len(root):]
        ceiling,checked,strongest=continuation_limit(ql,qr,root,suffix,query,form)
        word_ceilings[form]=ceiling
        proposed=entry['probability'];entry['probability']=min(proposed,ceiling)
        preferred[form]=(query,entry['probability'],0.0)
        if checked:
            guards.append({'surface':form,'qstring':query,'proposed_log10':proposed,
                'final_log10':entry['probability'],'checked_continuations':checked,
                'ceiling_applied':entry['probability']<proposed,'strongest':strongest,
                'role':'action-form-dependency'})
    for index,row in enumerate(pool.values(),1):
        left,right = row['previous'],row['current'];surface=row['surface']
        ql,qr = row['qstring'].split(' ');query=ql+qr
        baseline = reference.path(query)
        documents = support[(left,right)]
        row.update(baseline_text=baseline['text'],baseline_score=baseline['score'],
                   training_documents=documents,
                   left_preferred=reference.best(ql,'','!')[0]==left if ql in reference.words else True,
                   right_preferred=bool(reference.words.get(qr) and reference.words[qr][0][0]==right))
        if surface in model_words or surface in source_words_set:
            row['status']='existing-word-preserved'
        elif len(surface)>config['full_unigram_maximum_characters']:
            row['status']='inactive-length'
        else:
            bonus = compound_bonus if row['rule']=='typed-object' else form_bonus
            proposed = semantic_component(left,row['root'])+preferred[right][1]+preferred[left][2]+bonus
            proposed = protect(query,surface,min(confidence_ceiling(documents),proposed))
            ceiling,checked,strongest=continuation_limit(ql,qr,left,right,query,surface)
            score=min(proposed,ceiling)
            entry={'kind':'unigram','surface':surface,'previous':'','current':surface,
                   'qstring':query,'probability':score,'root':row['root'],'class':row['class'],
                   'rule':row['rule'],'route':'unigram-only', 'training_documents':documents}
            # Different valid word boundaries may describe the same new word.
            # Keep the strongest constituent estimate but every applicable ceiling.
            raw_scores[surface]=max(raw_scores.get(surface,float('-inf')),proposed)
            word_ceilings[surface]=min(word_ceilings.get(surface,float('inf')),ceiling)
            entry['probability']=min(raw_scores[surface],word_ceilings[surface])
            unigrams[surface]=entry
            standalone = score+reference.forced_prefix_tail(query,query,surface)>baseline['score']
            row.update(status='active-unigram',route='unigram-only',proposed_log10=proposed,
                       final_log10=score,continuation_ceiling=ceiling if math.isfinite(ceiling) else '',
                       continuation_checks=checked,standalone_winner=standalone)
            if checked:
                guards.append({'surface':surface,'qstring':query,'proposed_log10':proposed,
                    'final_log10':score,'checked_continuations':checked,
                    'ceiling_applied':score<proposed,'strongest':strongest})
        decisions[row['status']]+=1
        if index%5000==0:
            env.log.progress('unigram routing',index,len(pool))
    # Every boundary sharing a surface sees the final aggregate score. No later
    # decomposition can undo a ceiling established by an earlier decomposition.
    for row in pool.values():
        if row['status']=='active-unigram':
            row['final_log10']=unigrams[row['surface']]['probability']
    for word,ceiling in word_ceilings.items():
        assert unigrams[word]['probability'] <= ceiling
    evidence={'compound':compound_evidence,'action_form':form_evidence,
              'training_sources':training_sources,'supported_pairs':len(support),
              'attested_lexical_strings':len(lexical_support),
              'decision_counts':dict(decisions),'protected_new_homophones':collision_cap,
              'continuation_guard_rows':len(guards),
              'continuation_ceilings_applied':sum(r['ceiling_applied'] for r in guards),
              'new_bigram_rows':0,'policy':config,
              'score_reference_note':'Frozen ordinary paths with one injected-prefix comparison. Actual native replay, composition boundaries and complete corpus results remain decisive.'}
    return unigrams,{},guards,evidence,list(pool.values())
