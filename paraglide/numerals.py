"""English whole numbers in explicitly numeric parts of a command."""
import re

_SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUES = {word: i for i, word in enumerate(_SMALL)}
_VALUES.update({word: i*10 for i, word in enumerate(_TENS, 2)})
_ONES = "|".join(_SMALL[1:10])
_PAIR = rf"(?:(?:{'|'.join(_TENS)})(?:[ -](?:{_ONES}))?|{'|'.join(_SMALL[1:])})"
_NUMBER = re.compile(rf"\b(?:(?:{_ONES}) hundred(?: (?:and )?{_PAIR})?|{_PAIR}|zero)\b")


def number_words(text: str) -> str:
    """Convert zero through nine hundred and ninety-nine in lower-case text.

    Keep separate numbers separate. A hyphen joins a tens word and a unit
    only. Never apply this to free-form dictation, names or file paths.
    """
    def convert(match):
        total = 0
        for part in match[0].replace("-", " ").split():
            if part == "hundred":
                total *= 100
            elif part != "and":
                total += _VALUES[part]
        return str(total)

    return _NUMBER.sub(convert, text)
