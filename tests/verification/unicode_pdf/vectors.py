"""Original verification strings, independent of the renderer's segmentation."""

VECTORS = [
    ('conjuncts', 'ক্ষুদ্র শিক্ষার্থীর জ্ঞানে যুক্ত শক্তি ও শ্রদ্ধা।'),
    ('vowels', 'কি কী কু কূ কৃ কে কৈ কো কৌ কং কঃ কঁ'),
    ('repha', 'কর্ম অর্থ অর্ক বর্ষ দর্শন নির্বাণ'),
    ('consonant-combinations', 'ক্র গ্র ত্র শ্র ক্ষ জ্ঞ ঙ্ক ঙ্গ ন্দ ন্ধ ম্প স্ব'),
    ('joiners', 'ক্\u200dষ ক্\u200cষ র্\u200dয র্\u200cয'),
    ('no-space-transitions', 'Latinবাংলা2026caféকর্মABCজ্ঞানে42'),
    ('combining-latin', 'Cafe\u0301 re\u0301sume\u0301 A\u030angstro\u0308m'),
    ('precomposed-latin', 'Café résumé Ångström naïve façade'),
    ('numbers-punctuation', 'বাংলা ০১২৩৪৫৬৭৮৯। Latin 0123456789; শেষ॥'),
    ('internal-spaces', 'শিক্ষা  ও   গবেষণা: Latin  spaces.'),
    ('bangla-context-joiners', 'Latinক্\u200dষ2026ক্\u200cষEnd'),
    ('literal-markup', '<b>জ্ঞানের শক্তি</b> & Latin <script>inert</script>'),
]

NEGATIVE_TEXT = 'ক্ষুদ্র শিক্ষার্থীর কর্মে জ্ঞানের শক্তি'
NO_SPACE_BOUNDARY = 'Latinবাংলাক্ষুদ্রজ্ঞানে2026কর্মশ্রদ্ধাABC'
LONG_CLUSTER_TEXT = ('ক্ষুদ্রজ্ঞানেরকর্মশক্তি' * 520)

EXPECTED_FONTS = {
    'latin': {'sha256': 'ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280',
              'basename': 'DejaVuSans.ttf'},
    'bengali': {'sha256': '403ab40ccdc302a38c85c9dfeb2bd5909d8d86e608b9c8417cd691154b68666f',
                'basename': 'Lohit-Bengali.ttf'},
}
