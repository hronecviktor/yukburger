"""Finds reviews that are in the projects already."""

from difflib import SequenceMatcher

from yukburger.project import Review
from yukburger.script import words

FEW = 5  # words. Different people do write "Very good food".


def same(one: Review, other: Review) -> bool:
    """Whether two reviews are most likely the same one, perhaps from another screenshot."""
    if one.author and one.author == other.author and one.place == other.place and words(one.text) == words(other.text):
        return True
    short, long = sorted(
        [(words(one.text), one.cut_off), (words(other.text), other.cut_off)], key=lambda it: len(it[0])
    )
    if len(short[0]) < FEW:
        return False
    if short[1]:
        # The last word may be cut off too.
        beginning = short[0][:-1]
        return long[0][: len(beginning)] == beginning
    if len(short[0]) < 0.8 * len(long[0]):
        return False
    # The reading model doesn't always read a typo or an emoji the same way.
    return SequenceMatcher(None, short[0], long[0], autojunk=False).ratio() >= 0.9
