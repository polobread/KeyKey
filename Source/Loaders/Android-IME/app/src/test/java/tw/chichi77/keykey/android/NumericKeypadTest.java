package tw.chichi77.keykey.android;
import static org.junit.Assert.*;
import org.junit.Test;

public final class NumericKeypadTest {
    @Test public void pagingUsesLegacyShiftWithoutOverridingItsViewState() {
        var page=new NumericKeypad(); page.configure(true,true);
        boolean shifted=true;
        if(page.cycle(shifted)) shifted=!shifted;
        assertFalse(shifted); assertFalse(page.showsKeypad(InputEngine.InputMode.NUMBER));
        if(page.cycle(shifted)) shifted=!shifted;
        assertTrue(shifted); assertFalse(page.showsKeypad(InputEngine.InputMode.NUMBER));
        if(page.cycle(shifted)) shifted=!shifted;
        assertTrue(shifted); assertTrue(page.showsKeypad(InputEngine.InputMode.NUMBER));
        page.synchronize(InputEngine.InputMode.ENGLISH);
        page.configure(false,true);
        assertFalse(page.showsKeypad(InputEngine.InputMode.NUMBER));
    }
    @Test public void fourRowsKeepDoubleWidthInputsAndOriginalControlHole() {
        for(float width:new float[]{320,430,844}) for(float height:new float[]{160,330})
            for(boolean computer:new boolean[]{false,true}) for(boolean shifted:new boolean[]{false,true}) {
                float systemLeft = width * .88f;
                var keys=NumericKeypad.keys(width,height,3,computer,shifted,systemLeft);
                assertEquals(27, keys.size());
                float narrow=keys.get(0).right()-keys.get(0).left();
                for(var key:keys) if("0123456789/*-.=+".contains(key.action()))
                    assertEquals(2*narrow+3,key.right()-key.left(),.001);
                var bottom=computer ? java.util.List.of("0",".","=") : java.util.List.of(".","0","=");
                assertEquals(bottom,keys.subList(keys.size()-4,keys.size()-1).stream().map(NumericKeypad.Key::action).toList());
                var one=keys.stream().filter(k->k.action().equals("1")).findFirst().orElseThrow();
                var seven=keys.stream().filter(k->k.action().equals("7")).findFirst().orElseThrow();
                assertTrue(computer ? seven.top()<one.top() : one.top()<seven.top());
                for(int i=0;i<keys.size();i++) {
                    var k=keys.get(i); assertTrue(k.left()>=0&&k.top()>=0&&k.right()<=width+.001&&k.bottom()<=height+.001);
                    assertFalse(k.left()<width && k.right()>systemLeft && k.top()<height && k.bottom()>height*.8f);
                    for(var other:keys.subList(i+1,keys.size()))
                        assertFalse(k.left()<other.right()&&other.left()<k.right()&&k.top()<other.bottom()&&other.top()<k.bottom());
                }
                String[] expected=shifted ? new String[]{"&","|","{","}",";","^","\"","'","\\","@","_"}
                    : new String[]{"(",")","<",">",":","?","~","!","$","#","%"};
                for(String action:expected) assertTrue(keys.stream().anyMatch(k->k.action().equals(action)));
                for(String control:new String[]{"ENTER","SPACE","SHIFT","BACKSPACE","MODE","SYMBOL","SETTINGS"})
                    assertFalse(keys.stream().anyMatch(k->k.action().equals(control)));
            }
    }
    @Test public void splitPageKeepsDigitsLeftAndFullWidthPunctuationInTheFirstRightColumn() {
        for(float width:new float[]{320,430,844}) for(float height:new float[]{160,330})
            for(boolean computer:new boolean[]{false,true}) for(boolean shifted:new boolean[]{false,true}) {
                float gap=Math.min(80,width*.1f), leftEdge=(width-gap)/2, rightEdge=(width+gap)/2;
                var keys=NumericKeypad.splitKeys(width,height,3,computer,shifted,gap);
                assertEquals(31,keys.size());
                String[] punctuation={"，","。","、","？"};
                for(int row=0;row<4;row++) {
                    String action=punctuation[row];
                    var key=keys.stream().filter(k->k.action().equals(action)).findFirst().orElseThrow();
                    assertEquals(rightEdge,key.left(),.001);
                    assertEquals(keys.get(row*8).top(),key.top(),.001);
                }
                var narrow=keys.stream().filter(k->k.action().equals("，")).findFirst().orElseThrow();
                for(var key:keys) {
                    assertTrue(key.right()<=leftEdge+.001 || key.left()>=rightEdge-.001);
                    assertTrue(key.left()>=0&&key.top()>=0&&key.right()<=width+.001&&key.bottom()<=height+.001);
                    if("0123456789.=".contains(key.action())) assertTrue(key.right()<=leftEdge+.001);
                    if("/*-+".contains(key.action())) assertTrue(key.left()>=rightEdge);
                    if("0123456789.=/*-+".contains(key.action()))
                        assertEquals((narrow.right()-narrow.left())*2+3,key.right()-key.left(),.001);
                }
                for(int index=0;index<keys.size();index++) for(var other:keys.subList(index+1,keys.size())) {
                    var key=keys.get(index);
                    assertFalse(key.left()<other.right()&&other.left()<key.right()&&key.top()<other.bottom()&&other.top()<key.bottom());
                }
                var digits=computer ? java.util.List.of("7","8","9","4","5","6","1","2","3","0",".","=")
                        : java.util.List.of("1","2","3","4","5","6","7","8","9",".","0","=");
                assertEquals(digits,keys.stream().filter(k->k.right()<=leftEdge+.001).map(NumericKeypad.Key::action).toList());
                var symbols=shifted ? java.util.List.of("，","&","|","/","\\","。","{","}","*","@","、",";","^","-","_","？","\"","'","+")
                        : java.util.List.of("，","(",")","/","$","。","<",">","*","#","、",":","?","-","%","？","~","!","+");
                assertEquals(symbols,keys.stream().filter(k->k.left()>=rightEdge-.001).map(NumericKeypad.Key::action).toList());
            }
    }

}
