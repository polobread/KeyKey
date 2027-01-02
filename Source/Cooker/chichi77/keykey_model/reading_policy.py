"""Data-driven lexical-sense constraints for generated readings only."""
import re
from .readings import reading
class ReadingPolicy:
    def __init__(self,data,geographic):
        self.data=data;self.geographic=geographic
    def reasons(self,query,word,exact):
        if query in exact.get(word,{}) or self.geographic(word):return []
        return [reason for i in range(len(word))
                for reason in self.syllable_reasons(reading(query[2*i:2*i+2]), word, i)]

    def syllable_reasons(self, sound, word, index):
        """Check one component in the complete word's lexical context."""
        reasons=[];ch=word[index];specific=self.data['specific_allowed'].get(word,{})
        if ch in specific and sound not in specific[ch]:
            return ['reviewed word sense: '+ch]
        for rule in self.data['constraints']:
            if ch!=rule['character']:continue
            if rule.get('word_group') and word not in self.data[rule['word_group']]:continue
            if rule.get('ends_with') and not word.endswith(rule['ends_with']):continue
            if rule.get('pattern') and not re.fullmatch(rule['pattern'],word):continue
            if word in rule.get('except_words',[]) or any(s in word for s in rule.get('unless_contains',[])):continue
            if sound in rule.get('blocked',[]) or ('allowed' in rule and sound not in rule['allowed']):
                return [rule['reason']]
        if sound in self.data['other_senses'].get(ch,[]):
            exception=self.data['other_sense_exceptions'].get(ch,{})
            if not (word in exception.get('words',[]) or any(s in word for s in exception.get('contains',[]))
                    or (exception.get('pattern') and re.search(exception['pattern'],word))):
                reasons.append('other lexical/historical sense: '+ch+'/'+sound)
        return reasons
