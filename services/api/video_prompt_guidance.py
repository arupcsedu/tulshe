"""Explainable pre-quote video guidance; never edits or submits user input.

This small cue check asks for a subject/scene and motion or an explicit still
intent. It is not a quality, safety or language classifier. Camera and style
details are optional. Only new quote creation calls enforce it: accepted quotes
and jobs keep their existing validation and immutable original input.
"""
from __future__ import annotations

import re
import unicodedata

VERSION = 'video-prompt-guidance-v1'
METHOD = 'deterministic-cues-v1'
MISSING_SUBJECT = 'subject_scene'
MISSING_ACTION = 'action_motion_or_still'

# Unicode letter/mark tokens below retain Indic vowel marks; Python's \w alone
# splits those words. Unspaced CJK descriptions do not need English separators.
_REQUEST_WORDS = '''a an the and or with without of for in on at to from into
is are was were be been being will shall should would could can must may might
has have had its their our all every no not never avoid exclude do dont
please make create generate show render draw produce give me us my your this
that it video videos movie clip animation animated scene scenes shot shots image images photo photos picture pictures
keep maintain subject setting thing things object objects
something anything some any only just hi hello hey motion movement slowly quickly gently naturally beautiful nice good best quality high cinematic realistic
photorealistic detailed ultra hd uhd k 4k 8k resolution aspect ratio style camera
lighting lighted professional amazing cool test prompt original abstract red
blue green white black yellow pink purple grey gray brown golden silver
un une le la les de des du et ou avec sans pour dans sur un vidéo video faire
créer creer génère genere montre joli belle beau cinéma cinema qualité
el los las una unos unas y o con sin del para por vídeo crear genera hacer
bonito bonita hermoso hermosa calidad cinematográfico cinematografico
um uma os as e com sem vídeo criar gerar mostrar bonito bonita qualidade
ein eine der die das und oder mit ohne bitte video erstellen machen schön
uno una il lo gli un video crea creare mostra bello bella qualità
একটি একটা এক এই সেই আমার আমাকে দয়া করে ভিডিও ভিডিওটি বানাও তৈরি করো করুন
দেখাও সুন্দর ভালো ভাল মানের সিনেমাটিক দৃশ্য দৃশ্যটি দৃশ্যটিতে ছবি ছবিটি শুধু কিছু যা এবং বা দিয়ে দিয়ে
করে দাও দিন আপনি পারো পারবেন চাই চাইছি হবে হচ্ছে যেন লাল নীল সবুজ সাদা কালো হলুদ গোলাপি
एक यह वह मेरे मुझे कृपया वीडियो बनाओ बनाएं बनाएँ बना बनाना सुंदर अच्छा
बनाएँ और या का की के को में पर से केलिए लाल नीला हरा सफेद काला
هذا هذه ذلك من في على إلى مع بدون فيديو مقطع إنشاء أنشئ اصنع اعرض جميل
сделай создать создай видео ролик красивый красивая это этот эта и или с без
一个 一段 这个 那个 请 生成 制作 视频 影片 画面 美丽 好看 高清 电影感
この その 動画 映像 作成 生成 してください 美しい 綺麗
이 그 동영상 영상 만들어 생성 해주세요 만들어주세요 생성해주세요 만들기 아름다운 좋은
'''
_STOP = {unicodedata.normalize('NFKC', word).casefold() for word in _REQUEST_WORDS.split()}

_LATIN_ACTION = re.compile(
    r'(?<!\w)(?:walk\w*|run(?:s|ning)?|ran|fly|flies|flying|flew|drift\w*|rotat\w*|'
    r'mov(?:e|es|ed|ing)|motion|movement|animat(?:e|es|ing)|motionless|static|stationary|still(?:ness)?|freez(?:e|es|ing)|frozen|immobility|immobilit\w*|rest(?:s|ing)?|'
    r'stay\w*|remain\w*|unchang\w*|stand\w*|sit(?:s|ting)?|flow\w*|float\w*|'
    r'sway\w*|flutter\w*|fall\w*|dance\w*|danc(?:es|ing)|leap\w*|jump\w*|'
    r'turn\w*|look\w*|watch\w*|blink\w*|sing\w*|roll\w*|revolv\w*|'
    r'zoom\w*|pan(?:s|ning)?|track\w*|orbit\w*|tilt\w*|push\w*|pull\w*|'
    r'gallop\w*|ripp\w*|wave\w*|shimmer\w*|glow\w*|bloom\w*|open\w*|'
    r'fight(?:s|ing)?|fought|battl\w*|close\w*|smile\w*|laugh\w*|pour\w*|splash\w*|driv\w*|'
    r'camina\w*|corre\w*|vuela\w*|gira\w*|baila\w*|flota\w*|quiet[oa]s?|'
    r'inm[oó]vil\w*|est[aá]tic\w*|permanece\w*|anda\w*|caminh\w*|dança\w*|'
    r'voa\w*|parad[oa]\w*|im[oó]vel|marche\w*|court|courir|vole\w*|tourne\w*|'
    r'danse\w*|immobile\w*|fig[ée]\w*|reste\w*|bouge\w*|stillsteh\w*|'
    r'läuft|laufen|rennt|gehen|geht|flieg\w*|dreht|steh\w*|ruht|sitzt|sitzen|cammina\w*|'
    r'vola\w*|ruota\w*|ferm[oa])(?=$|\W)', re.IGNORECASE)

_SCRIPT_ACTIONS = tuple(unicodedata.normalize('NFKC', item).casefold() for item in (
    # Bengali, Hindi and other Indic scripts.
    'হাঁট', 'দৌড়', 'দৌড়', 'উড়', 'উড়', 'ঘুর', 'নাচ', 'ভাস', 'বয়ে', 'বয়ে',
    'ঝর', 'নড়', 'নড়', 'দুল', 'দাঁড়', 'দাঁড়', 'বসে', 'বসা', 'স্থির', 'নিশ্চল',
    'কাঁপ', 'চল', 'থাক', 'ফুট', 'ডুব', 'ওঠ', 'উঠ', 'ঝল', 'ভেসে',
    'চলমান', 'পড়ছে', 'পড়ছে', 'যাচ্ছে', 'আসছে', 'ছুট', 'গড়', 'গড়', 'হাস', 'খেল',
    'चल', 'दौड़', 'उड़', 'घूम', 'नाच', 'बह', 'गिर', 'लहर', 'हिल', 'खड़', 'स्थिर', 'बैठ',
    'நட', 'ஓட', 'பற', 'சுழ', 'நடன', 'அசை', 'நிலை', 'நிற்க',
    'నడ', 'పరుగ', 'ఎగుర', 'తిరుగ', 'కదల', 'స్థిర',
    'ನಡೆ', 'ಓಡು', 'ಹಾರು', 'ತಿರುಗ', 'ಸ್ಥಿರ', 'നട', 'ഓട', 'പറ', 'കറങ്ങ', 'നിശ്ചല',
    # Arabic, Hebrew and Cyrillic.
    'يمشي', 'تمشي', 'يركض', 'تركض', 'يطير', 'تطير', 'يدور', 'تدور', 'يتحرك', 'تتحرك',
    'ثابت', 'ساكن', 'بلا حركة', 'دون حركة', 'لا يتحرك',
    'הולך', 'רצה', 'מסתובב', 'עומד', 'קפוא', 'ללא תנועה',
    'идёт', 'идет', 'ходит', 'бежит', 'бегут', 'летит', 'летают', 'вращ', 'танц',
    'плыв', 'неподвиж', 'статич', 'стоит', 'сидит', 'сидят', 'кача', 'движ',
    # Chinese, Japanese and Korean descriptions need no whitespace tokenizer.
    '行走', '奔跑', '跑', '飞', '飛', '旋转', '旋轉', '转动', '轉動', '飘', '漂',
    '落', '跳', '静止', '靜止', '不动', '不動', '固定', '走る', '歩', '飛ぶ', '回転',
    '踊', '揺', '動かない', '걷', '달리', '뛰', '날아', '회전', '움직', '정지', '고정',
))
_STILL_PHRASE = re.compile(r'(?<!\w)(?:no|without|zero)\s+(?:camera\s+|subject\s+)?(?:motion|movement|action)|'
                           r'(?<!\w)(?:do\s+not|don.t)\s+(?:add\s+)?(?:camera\s+)?move(?:ment)?|'
                           r'(?<!\w)(?:sin\s+movimiento|sans\s+mouvement|ohne\s+bewegung)(?=$|\W)', re.I)
_CONTINUING_INTENT = re.compile(r'(?<!\w)(?:(?:do\s+not|don.t|never)\s+(?:stop|pause|halt)|no\s+stopping)(?=$|\W)', re.I)
_NEGATIVE_START = re.compile(
    r'^(?:no\b|not\b|never\b|without\b|avoid\b|exclude\b|do\s+not\b|don.t\b|'
    r'sin\b|sans\b|pas\s+de\b|aucun\w*|ohne\b|keine?\b|нет\b|без\b|'
    r'不要|没有|沒有|無|なし|بدون\b|لا\s|কোনো\s|কোনও\s)', re.I)
_COMMAND_START = re.compile(r'^(?:(?:please\s+)?(?:make|create|generate|show|render)\s+)'
                            r'(?:(?:a|an|the)\s+)?(?:(?:video|clip|animation|movie)\s+(?:of\s+)?)?', re.I)
SUBJECT_PLACEHOLDER = '[Describe a permitted subject or scene here.]'
_DEFAULT_EXCLUSIONS = {
    'all': ('object', 'objects', 'thing', 'things', 'বস্তু', 'অবজেক্ট', 'वस्तु',
            'objetos', 'objets', 'objekte', '物体', '物體', 'オブジェクト', 'предмет', 'объект', 'أشياء', 'أجسام'),
    'shape': ('shape', 'shapes', 'geometric', 'geometry', 'আকার', 'জ্যামিতিক', 'आकृति',
              'forma', 'formas', 'forme', 'formes', 'geometrisch', '形状', '形狀', '図形', 'фигур', 'أشكال'),
    'landscape': ('landscape', 'landscapes', 'scenery', 'nature', 'ল্যান্ডস্কেপ', 'প্রকৃতি', 'প্রাকৃতিক দৃশ্য',
                  'परिदृश्य', 'paisaje', 'paisajes', 'paysage', 'paysages', 'landschaft', '风景', '風景', '景色', 'пейзаж', 'مناظر'),
    'plant': ('plant', 'plants', 'vegetation', 'tree', 'trees', 'flower', 'flowers', 'grass', 'গাছ', 'উদ্ভিদ',
              'पेड़', 'पौधे', 'planta', 'plantas', 'plante', 'plantes', 'pflanze', 'pflanzen', '植物', '植木', 'растени', 'نبات'),
}


def _normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold()
                   if unicodedata.category(c) != 'Cf')


def _words(value):
    word = []
    for char in value:
        if unicodedata.category(char)[0] in {'L', 'M'}:
            word.append(char)
        elif word:
            yield ''.join(word)
            word = []
    if word:
        yield ''.join(word)


def _has_action(value):
    return bool(_LATIN_ACTION.search(value) or _STILL_PHRASE.search(value) or _CONTINUING_INTENT.search(value)
                or any(cue in value for cue in _SCRIPT_ACTIONS))


def _pure_action(word):
    if _LATIN_ACTION.fullmatch(word):
        return True
    # Avoid calling a complete unspaced CJK sentence a verb-only prompt.
    if any('CJK' in unicodedata.name(char, '') or 'HIRAGANA' in unicodedata.name(char, '')
           or 'KATAKANA' in unicodedata.name(char, '') for char in word):
        return word in _SCRIPT_ACTIONS
    return any(word.startswith(cue) and len(word) - len(cue) <= 3 for cue in _SCRIPT_ACTIONS)


def _unspaced_content(word):
    """Strip known request boilerplate, not CJK vocabulary in general."""
    if not any('CJK' in unicodedata.name(char, '') or 'HIRAGANA' in unicodedata.name(char, '')
               or 'KATAKANA' in unicodedata.name(char, '') for char in word):
        return word
    result = word
    boilerplate = [token for token in _STOP if len(token) > 1 and not token.isascii()]
    for token in sorted((*boilerplate, *_SCRIPT_ACTIONS), key=len, reverse=True):
        result = result.replace(token, '')
    for token in ('している', 'しています', 'した', 'する'):
        result = result.replace(token, '')
    return ''.join(char for char in result if char not in '的地得をがはにとで')


def _has_subject(value):
    value = value.replace(_normalized(SUBJECT_PLACEHOLDER), '')
    for clause in re.split(r'[.!?。！？\n;；]+', value):
        clause = _COMMAND_START.sub('', clause.strip())
        if _NEGATIVE_START.match(clause):
            continue
        for word in _words(clause):
            if word in _STOP or _pure_action(word):
                continue
            word = _unspaced_content(word)
            if not word:
                continue
            # A one-character Han/Kana/Hangul noun can be a complete subject.
            if len(word) > 1 or any('CJK' in unicodedata.name(c, '') or 'HIRAGANA' in unicodedata.name(c, '')
                                    or 'KATAKANA' in unicodedata.name(c, '') or 'HANGUL' in unicodedata.name(c, '')
                                    for c in word):
                return True
    return False


def _default_mentioned(text, category):
    # Missing-subject inputs are often exclusions. Avoid an explicitly named
    # category even if the heuristic cannot determine its grammatical polarity.
    # This is deliberately conservative rather than claiming negation parsing.
    for raw in (*_DEFAULT_EXCLUSIONS['all'], *_DEFAULT_EXCLUSIONS[category]):
        cue = _normalized(raw)
        if cue.isascii():
            if re.search(r'(?<!\w)' + re.escape(cue) + r'(?!\w)', text):
                return True
        elif cue in text:
            return True
    return False


def analyze_video_prompt(prompt, *, has_reference=False, has_master=False):
    """Return advisory defaults without changing a single original character.

    A selected reference can identify the visible subject; audio alone supplies
    no visual subject or motion. These flags grant no asset access or authority.
    Quote validation still checks the actual selected source and all route rules.
    """
    if not isinstance(prompt, str):
        raise ValueError('Use a text video prompt.')
    try:
        prompt.encode('utf-8', 'strict')
    except UnicodeError:
        raise ValueError('Use a valid UTF-8 video prompt.') from None
    if type(has_reference) is not bool or type(has_master) is not bool:
        raise ValueError('Source indicators must be booleans.')
    text = _normalized(prompt)
    subject = (has_reference or _has_subject(text)) and _normalized(SUBJECT_PLACEHOLDER) not in text
    action = _has_action(text)
    missing = ([MISSING_SUBJECT] if not subject else []) + ([MISSING_ACTION] if not action else [])
    defaults = []
    if not subject:
        # Defaults are proposals, never inferred user facts. Keep all original
        # exclusions visible. An explicit still cue suppresses a motion default.
        options = (
            ('shape', 'An original geometric shape is centered in an uncluttered scene.'),
            ('landscape', 'A simple natural landscape fills the scene.'),
            ('plant', 'A small green plant sits in a plain setting.'),
        )
        chosen = next((line for category, line in options if not _default_mentioned(text, category)), SUBJECT_PLACEHOLDER)
        label = ('Suggested subject placeholder — replace with a permitted scene'
                 if chosen == SUBJECT_PLACEHOLDER else 'Suggested subject/scene default')
        defaults.append({'cue': MISSING_SUBJECT, 'text': chosen, 'label': label})
    if not action:
        defaults.append({'cue': MISSING_ACTION, 'text': 'Keep the scene still with no subject or camera movement.',
                         'label': 'Suggested still-scene default'})
    suggested = prompt if not defaults else prompt + ('\n\n' if prompt else '') + '\n'.join(row['text'] for row in defaults)
    return {'schema_version': VERSION, 'analysis_method': METHOD, 'sufficient': not missing,
            'missing_cues': missing,
            'guidelines': ['Name the visible subject or setting, or select a reference image.',
                           'Describe what moves or changes, or explicitly ask for a still scene.',
                           'Camera, lighting and art-style details are optional. Keep your original exclusions.',
                           'Review or edit the suggestion, then explicitly use it before creating a video.'],
            'suggested_prompt': suggested, 'added_defaults': defaults,
            'original_prompt_preserved': True, 'requires_user_approval': bool(missing),
            'selected_sources': {'reference': has_reference, 'master': has_master},
            'quality_qualified': False}


def explicit_video_request(body):
    """Recognize composer video intent without resolving a model or preparing it."""
    ident = body.get('capability_id', '')
    if isinstance(ident, str) and ident.startswith('export-'):
        return False
    return bool(body.get('mode_group') == 'video' or body.get('task_type') == 'video'
                or isinstance(ident, str) and ident.startswith('video-'))


def assert_video_prompt(body):
    from .errors import fail
    from .prompt_envelope import validate, PromptEnvelopeError
    inputs = body.get('input', {})
    prompt = inputs.get('prompt') if isinstance(inputs, dict) else None
    if not isinstance(prompt, str):
        return  # Existing transport validation owns invalid wire types.
    try:
        validate(body)
    except PromptEnvelopeError as error:
        fail(422, 'input_limit_exceeded', str(error))
    guidance = analyze_video_prompt(prompt,
        has_reference=bool(inputs.get('reference_asset_id')),
        has_master=bool(inputs.get('master_asset_id')))
    if not guidance['sufficient']:
        fail(422, 'video_prompt_needs_detail',
             'Add a visible subject or scene and an action, or explicitly request a still scene.',
             video_prompt_guidance=guidance)
