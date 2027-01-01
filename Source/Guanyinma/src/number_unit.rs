//! Recognize a written numeral followed by a unit on the existing word path.

const UNITS: &str = "歲 足歲 週歲 個月 個星期 個禮拜 小時 鐘頭 分鐘 秒鐘 毫秒 年 月 週 天 日 秒 晚 夜 塊錢 美元 美金 歐元 港元 港幣 日圓 日幣 台幣 臺幣 人民幣 新台幣 新臺幣 元 圓 塊 平方公里 平方公尺 平方米 公里 公尺 公分 公釐 米 毫米 厘米 英里 英尺 英吋 公斤 公克 毫克 克 噸 公升 毫升 升 加侖 毫安 安培 瓦 伏特 度 倍 成 折 個 位 人 名 件 份 張 箱 瓶 杯 罐 盒 包 袋 碗 盤 片 條 顆 隻 只 本 冊 頁 段 欄 列 排 家 戶 間 部 台 臺 輛 架 艘 桶 雙 對 組 套 筆 項 款 種 類 次 回 場 局 站 票 封 通 口 棟 層 樓 點 點半 點整 點鐘 時 格 束 支 枝 粒 碟 席 串 丸 班 階 級 期 季 屆 章 節 輪 路 街 巷 弄 號 室";
const ZERO: &str = "零〇○";
const DIGITS: &str = "一二兩三四五六七八九壹貳參肆伍陸柒捌玖";

fn digit(c: char) -> bool {
    ZERO.contains(c) || DIGITS.contains(c)
}

fn place(c: char) -> u8 {
    match c {
        '十' | '拾' => 1,
        '百' | '佰' => 2,
        '千' | '仟' => 3,
        '萬' => 4,
        '億' => 8,
        '兆' => 12,
        _ => 0,
    }
}

fn arabic_digit(c: char) -> bool {
    c.is_ascii_digit() || ('０'..='９').contains(&c)
}

fn arabic_prefix(text: &str) -> Option<(&str, &str)> {
    let body = text.strip_prefix(['-', '+', '－', '＋']).unwrap_or(text);
    if !body.starts_with(arabic_digit) {
        return None;
    }
    let end = body
        .find(|c| !arabic_digit(c) && !matches!(c, ',' | '，' | '.' | '．'))
        .unwrap_or(body.len());
    let tentative = &body[..end];
    let number = tentative.trim_end_matches([',', '，', '.', '．']);
    let (integer, fraction) = number
        .split_once(['.', '．'])
        .map_or((number, None), |(integer, fraction)| {
            (integer, Some(fraction))
        });
    if fraction.is_some_and(|fraction| fraction.is_empty() || !fraction.chars().all(arabic_digit)) {
        return None;
    }
    let mut groups = integer.split([',', '，']);
    let first = groups.next()?;
    if first.is_empty() || !first.chars().all(arabic_digit) {
        return None;
    }
    if groups.clone().next().is_some()
        && (first.chars().count() > 3
            || groups.any(|group| group.chars().count() != 3 || !group.chars().all(arabic_digit)))
    {
        return None;
    }
    Some(text.split_at(text.len() - body.len() + number.len()))
}

pub fn is_arabic_number(text: &str) -> bool {
    arabic_prefix(text).is_some_and(|(_, suffix)| suffix.is_empty())
}

fn number_prefix(value: &str) -> (&str, &str) {
    let split = value
        .find(|c| !digit(c) && place(c) == 0 && c != '廿' && c != '卅')
        .unwrap_or(value.len());
    value.split_at(split)
}

fn is_number(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    if text.chars().all(digit) {
        return true;
    }
    if let Some(tail) = text.strip_prefix(['廿', '卅']) {
        return tail.is_empty() || (tail.chars().count() == 1 && tail.chars().all(digit));
    }
    let mut large = 16;
    let mut small = 4;
    let mut digit_pending = false;
    for c in text.chars() {
        if DIGITS.contains(c) {
            if digit_pending {
                return false;
            }
            digit_pending = true;
        } else if ZERO.contains(c) {
            if digit_pending {
                return false;
            }
        } else {
            let exponent = place(c);
            match exponent {
                0 => return false,
                1..=3 if exponent < small && (digit_pending || exponent == 1) => small = exponent,
                4..=12 if exponent < large && (digit_pending || small < 4) => {
                    large = exponent;
                    small = 4;
                }
                _ => return false,
            }
            digit_pending = false;
        }
    }
    true
}

fn number_and_suffix(text: &str) -> Option<&str> {
    if let Some((_, suffix)) = arabic_prefix(text) {
        return Some(suffix);
    }
    let (num, suffix) = number_prefix(text);
    is_number(num).then_some(suffix)
}

pub(crate) fn written_number(text: &str) -> bool {
    number_and_suffix(text) == Some("")
}

pub(crate) fn quantity_number(text: &str) -> bool {
    written_number(text)
        || text
            .strip_prefix(['第', '這', '那', '哪', '每', '各', '約', '共'])
            .is_some_and(written_number)
}

pub(crate) fn unit(text: &str) -> bool {
    matches!(text, "%" | "％") || UNITS.split_ascii_whitespace().any(|unit| unit == text)
}

/// Link two quantities within the numeric path. The right token may
/// contain its own unit, such as 五分鐘.
pub(crate) fn connects(connector: &str, following: &str) -> bool {
    match connector {
        "到" | "至" => {
            number_and_suffix(following).is_some_and(|suffix| suffix.is_empty() || unit(suffix))
        }
        "比" => written_number(following),
        _ => false,
    }
}

pub(crate) fn joins(previous: &str, current: &str) -> bool {
    quantity_number(previous) && unit(current)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn number_and_unit_are_two_independent_tokens() {
        for numeral in [
            "三十二",
            "一九九九",
            "兩萬零二",
            "32",
            "３２",
            "００３",
            "1,234.50",
        ] {
            assert!(written_number(numeral), "{numeral}");
            assert!(joins(numeral, "杯"));
            assert!(!joins(numeral, "一杯"));
            assert!(!joins(numeral, "茶"));
        }
        for prefix_or_word in ["第", "這", "中午", "1.2.3", "A123"] {
            assert!(!written_number(prefix_or_word));
            assert!(!joins(prefix_or_word, "杯"));
        }
        assert!(!written_number("第32"));
        assert!(!written_number("那三"));
        assert!(joins("三", "點半"));
        assert!(joins("四十", "元"));
        for prefix in ["第", "這", "那", "哪", "每", "各", "約", "共"] {
            assert!(!joins(prefix, "杯"));
            assert!(joins(&format!("{prefix}三"), "杯"));
            assert!(joins(&format!("{prefix}32"), "杯"));
            assert!(joins(&format!("{prefix}３２"), "杯"));
        }
    }

    #[test]
    fn currency_and_address_units_require_a_number() {
        for unit in [
            "新台幣",
            "新臺幣",
            "段",
            "巷",
            "弄",
            "號",
            "樓",
            "室",
            "路",
            "街",
        ] {
            assert!(joins("三", unit), "{unit}");
            assert!(joins("12", unit), "{unit}");
            assert!(joins("１２", unit), "{unit}");
            assert!(!joins("中山", unit), "{unit}");
        }
        assert!(!joins("三", "道"));
        assert!(!joins("四十", "号"));
        assert!(!joins("新台幣", "元"));
        assert!(joins("三百", "元"));
    }
}
