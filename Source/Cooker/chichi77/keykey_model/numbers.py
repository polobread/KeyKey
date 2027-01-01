"""Python model-time numeral/unit recognition; policy data is versioned JSON."""
import re
class NumberRules:
    def __init__(self,policy):
        self.policy=policy;self.zero=set(policy['zero']);self.digits=set(policy['digits']);self.places=policy['places'];self.units=set(policy['units'])|{'%','％'}
    def chinese(self,text):
        if not text:return False
        if all(c in self.zero|self.digits for c in text):return True
        if text[0] in '廿卅':return len(text)==1 or (len(text)==2 and text[1] in self.zero|self.digits)
        large=16;small=4;pending=False
        for c in text:
            if c in self.digits:
                if pending:return False
                pending=True
            elif c in self.zero:
                if pending:return False
            else:
                exponent=self.places.get(c,0)
                if 1<=exponent<=3 and exponent<small and (pending or exponent==1):small=exponent
                elif 4<=exponent<=12 and exponent<large and (pending or small<4):large=exponent;small=4
                else:return False
                pending=False
        return True
    def written(self,text):
        if not text:return False
        if self.chinese(text):return True
        d=r'[0-9０-９]'
        return bool(re.fullmatch(r'[+＋\-－]?(?:'+d+r'+|'+d+r'{1,3}(?:[,，]'+d+r'{3})+)(?:[.．]'+d+r'+)?',text))
    def joins(self,left,right):
        return bool(left and right in self.units and (self.written(left) or (left[0] in self.policy['quantity_prefixes'] and self.written(left[1:]))))
    def other(self,left,right):
        chars=set(self.policy['other_numeric_characters']);ln=bool(left) and all(c in chars for c in left);rn=bool(right) and all(c in chars for c in right)
        return bool(left and right and ((ln and (rn or right in self.policy['ranges'])) or (rn and (left in self.policy['quantity_prefixes'] or left in self.policy['ranges']))))
