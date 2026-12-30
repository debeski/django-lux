"""The starter list of field labels: one clean answer each way."""

import ast
import re
from collections import Counter
from pathlib import Path

from django.test import SimpleTestCase

from dlux.lookup import normalize
from dlux.translations import labels
from dlux.translations.labels import ENGLISH_ONLY, LABELS

ENGLISH = re.compile(r"[A-Za-z][A-Za-z.']*(?: [A-Za-z][A-Za-z.']*)*")
# Plain letters only: no vowel marks, no tatweel, no direction characters.
ARABIC = re.compile(r'[\u0621-\u063A\u0641-\u064A]+(?: [\u0621-\u063A\u0641-\u064A]+)*')


class StarterLabelTests(SimpleTestCase):
    def setUp(self):
        self.pairs = [pair for pairs in LABELS.values() for pair in pairs]

    def assertNoneRepeat(self, texts):
        repeated = [text for text, count in Counter(map(normalize, texts)).items() if count > 1]
        self.assertEqual(repeated, [])

    def test_every_subject_holds_pairs(self):
        for subject, pairs in LABELS.items():
            with self.subTest(subject=subject):
                self.assertTrue(pairs)
                self.assertEqual({len(pair) for pair in pairs}, {2})

    def test_no_subject_is_written_twice(self):
        # Python keeps only the last of two equal keys, so the loss shows in the source alone.
        written = [
            key.value
            for node in ast.walk(ast.parse(Path(labels.__file__).read_text(encoding='utf-8')))
            if isinstance(node, ast.Dict)
            for key in node.keys
        ]
        self.assertEqual(written, list(LABELS))

    def test_everyday_labels_have_an_answer(self):
        everyday = (
            'National Number', 'Passport', 'Bank Account', 'Address', 'Invoice', 'Contract', 'Salary',
            'Supplier', 'Customer', 'Company', 'Document', 'Phone', 'Expiry Date',
        )
        known = {normalize(english) for english, _ in self.pairs}
        self.assertEqual([label for label in everyday if normalize(label) not in known], [])

    def test_each_side_is_clean_text_in_its_own_script(self):
        wrong = [pair for pair in self.pairs if not ENGLISH.fullmatch(pair[0]) or not ARABIC.fullmatch(pair[1])]
        self.assertEqual(wrong, [])

    def test_no_english_label_comes_twice(self):
        self.assertNoneRepeat(english for english, _ in self.pairs)

    def test_no_arabic_label_comes_twice(self):
        self.assertNoneRepeat(arabic for _, arabic in self.pairs)

    def test_an_answer_from_english_alone_shares_its_arabic_with_another_label(self):
        self.assertNoneRepeat(english for english, _ in ENGLISH_ONLY)
        answer = {arabic: english for english, arabic in self.pairs}
        for english, arabic in ENGLISH_ONLY:
            with self.subTest(english=english):
                self.assertRegex(english, ENGLISH)
                self.assertNotEqual(answer.get(arabic, english), english)
