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
    @Test public void onlyIntegratedControlsAddGlobeAndDismissWithoutMovingDigits() {
        for(float width:new float[]{320,430,844}) for(float height:new float[]{160,330}) for(boolean computer:new boolean[]{false,true}) {
            var plain=NumericKeypad.keys(width,height,3,computer,false);
            var integrated=NumericKeypad.keys(width,height,3,computer,true);
            assertFalse(plain.stream().anyMatch(k->k.action().equals("GLOBE")||k.action().equals("DISMISS")));
            assertTrue(integrated.stream().anyMatch(k->k.action().equals("GLOBE")));
            assertTrue(integrated.stream().anyMatch(k->k.action().equals("DISMISS")));
            for(String action:new String[]{"1","2","0","ENTER","+","."})
                assertEquals(plain.stream().filter(k->k.action().equals(action)).findFirst(),integrated.stream().filter(k->k.action().equals(action)).findFirst());
            for(var keys:java.util.List.of(plain,integrated)) {
                var digit=keys.stream().filter(k->k.action().equals("1")).findFirst().orElseThrow();
                for(var key:keys.subList(0,6)) {
                    assertEquals(digit.right()-digit.left(),key.right()-key.left(),.001);
                    assertEquals(digit.bottom()-digit.top(),key.bottom()-key.top(),.001);
                }
                for(int i=0;i<keys.size();i++) {
                    var k=keys.get(i); assertTrue(k.left()>=0&&k.top()>=0&&k.right()<=width+.001&&k.bottom()<=height+.001);
                    for(var other:keys.subList(i+1,keys.size())) assertFalse(k.left()<other.right()&&other.left()<k.right()&&k.top()<other.bottom()&&other.top()<k.bottom());
                }
            }
        }
    }
}
