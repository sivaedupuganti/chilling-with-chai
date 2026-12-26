"""Curated 150-country world flag trivia bank for Flag Quest.

Every entry uses a standard ISO 3166-1 alpha-2 country code compatible with
https://flagcdn.com/w640/{code}.png plus its exact Unicode regional-indicator
flag emoji fallback and 3 plausible distractors.
"""

from typing import Dict, List, Tuple


def _code_to_emoji(code: str) -> str:
    c = str(code or "").strip().upper()
    if len(c) != 2 or not c.isalpha():
        return "🏳️"
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in c)


# (iso2, country_name, [3 plausible distractors]) — 150 sovereign countries worldwide
_FLAG_SPECS: List[Tuple[str, str, Tuple[str, str, str]]] = [
    # Asia & Middle East
    ("jp", "Japan", ("China", "South Korea", "Taiwan")),
    ("in", "India", ("Ireland", "Niger", "Ivory Coast")),
    ("kr", "South Korea", ("Japan", "Mongolia", "Vietnam")),
    ("cn", "China", ("Vietnam", "North Korea", "Singapore")),
    ("th", "Thailand", ("Costa Rica", "Cambodia", "Malaysia")),
    ("vn", "Vietnam", ("China", "Morocco", "Turkey")),
    ("ph", "Philippines", ("Czechia", "Cuba", "Chile")),
    ("id", "Indonesia", ("Poland", "Monaco", "Singapore")),
    ("my", "Malaysia", ("United States", "Liberia", "Thailand")),
    ("sg", "Singapore", ("Indonesia", "Poland", "Bahrain")),
    ("pk", "Pakistan", ("Turkey", "Algeria", "Tunisia")),
    ("bd", "Bangladesh", ("Japan", "Palau", "Laos")),
    ("lk", "Sri Lanka", ("Bhutan", "Nepal", "Maldives")),
    ("np", "Nepal", ("Bhutan", "Sri Lanka", "Tibet")),
    ("bt", "Bhutan", ("Sri Lanka", "Nepal", "Cambodia")),
    ("mv", "Maldives", ("Mauritania", "Pakistan", "Comoros")),
    ("kh", "Cambodia", ("Laos", "Thailand", "Vietnam")),
    ("la", "Laos", ("Thailand", "Cambodia", "Myanmar")),
    ("mm", "Myanmar", ("Lithuania", "Ghana", "Bolivia")),
    ("mn", "Mongolia", ("Kazakhstan", "Kyrgyzstan", "Bhutan")),
    ("kz", "Kazakhstan", ("Uzbekistan", "Ukraine", "Palau")),
    ("uz", "Uzbekistan", ("Kazakhstan", "Azerbaijan", "Sierra Leone")),
    ("kg", "Kyrgyzstan", ("Kazakhstan", "North Macedonia", "Turkey")),
    ("tj", "Tajikistan", ("Iran", "Hungary", "Kurdistan")),
    ("tm", "Turkmenistan", ("Uzbekistan", "Pakistan", "Saudi Arabia")),
    ("af", "Afghanistan", ("Iran", "Iraq", "Tajikistan")),
    ("ir", "Iran", ("Tajikistan", "Iraq", "Hungary")),
    ("iq", "Iraq", ("Egypt", "Syria", "Yemen")),
    ("sa", "Saudi Arabia", ("Pakistan", "Nigeria", "Oman")),
    ("ae", "United Arab Emirates", ("Jordan", "Kuwait", "Sudan")),
    ("qa", "Qatar", ("Bahrain", "Latvia", "Austria")),
    ("bh", "Bahrain", ("Qatar", "Singapore", "Denmark")),
    ("kw", "Kuwait", ("United Arab Emirates", "Jordan", "Sudan")),
    ("om", "Oman", ("United Arab Emirates", "Yemen", "Madagascar")),
    ("ye", "Yemen", ("Egypt", "Iraq", "Syria")),
    ("jo", "Jordan", ("Kuwait", "United Arab Emirates", "Sudan")),
    ("lb", "Lebanon", ("Austria", "Peru", "Cyprus")),
    ("il", "Israel", ("Greece", "Argentina", "Finland")),
    ("cy", "Cyprus", ("Greece", "Malta", "Kosovo")),
    ("tr", "Turkey", ("Tunisia", "Morocco", "Pakistan")),
    ("ge", "Georgia", ("England", "Switzerland", "Denmark")),
    ("am", "Armenia", ("Colombia", "Romania", "Azerbaijan")),
    ("az", "Azerbaijan", ("Uzbekistan", "Turkey", "Pakistan")),
    ("bn", "Brunei", ("Malaysia", "Bhutan", "Timor-Leste")),
    ("tl", "Timor-Leste", ("Papua New Guinea", "Mozambique", "Guyana")),

    # Europe
    ("fr", "France", ("Netherlands", "Russia", "Luxembourg")),
    ("it", "Italy", ("Ireland", "Mexico", "Hungary")),
    ("de", "Germany", ("Belgium", "Spain", "Sweden")),
    ("gb", "United Kingdom", ("Australia", "New Zealand", "Iceland")),
    ("es", "Spain", ("Portugal", "Colombia", "Romania")),
    ("pt", "Portugal", ("Spain", "Brazil", "Morocco")),
    ("ie", "Ireland", ("Italy", "Ivory Coast", "India")),
    ("nl", "Netherlands", ("France", "Croatia", "Luxembourg")),
    ("be", "Belgium", ("Germany", "Romania", "Chad")),
    ("lu", "Luxembourg", ("Netherlands", "France", "Paraguay")),
    ("ch", "Switzerland", ("Austria", "Denmark", "Poland")),
    ("at", "Austria", ("Latvia", "Peru", "Poland")),
    ("pl", "Poland", ("Indonesia", "Monaco", "Austria")),
    ("se", "Sweden", ("Norway", "Finland", "Denmark")),
    ("no", "Norway", ("Iceland", "Denmark", "Finland")),
    ("dk", "Denmark", ("Switzerland", "Norway", "Austria")),
    ("fi", "Finland", ("Sweden", "Iceland", "Greece")),
    ("is", "Iceland", ("Norway", "Finland", "United Kingdom")),
    ("gr", "Greece", ("Uruguay", "Israel", "Cyprus")),
    ("ua", "Ukraine", ("Sweden", "Kazakhstan", "Poland")),
    ("cz", "Czechia", ("Philippines", "Slovakia", "Chile")),
    ("sk", "Slovakia", ("Slovenia", "Russia", "Serbia")),
    ("si", "Slovenia", ("Slovakia", "Russia", "Croatia")),
    ("hu", "Hungary", ("Italy", "Bulgaria", "Iran")),
    ("ro", "Romania", ("Chad", "Moldova", "Belgium")),
    ("bg", "Bulgaria", ("Hungary", "Italy", "Russia")),
    ("hr", "Croatia", ("Netherlands", "Serbia", "Paraguay")),
    ("rs", "Serbia", ("Russia", "Slovakia", "Croatia")),
    ("ba", "Bosnia and Herzegovina", ("Kosovo", "Ukraine", "Sweden")),
    ("me", "Montenegro", ("Albania", "North Macedonia", "Spain")),
    ("al", "Albania", ("Montenegro", "Turkey", "Switzerland")),
    ("mk", "North Macedonia", ("Kyrgyzstan", "Montenegro", "Japan")),
    ("lt", "Lithuania", ("Myanmar", "Bolivia", "Ghana")),
    ("lv", "Latvia", ("Austria", "Qatar", "Peru")),
    ("ee", "Estonia", ("Finland", "Botswana", "Latvia")),
    ("by", "Belarus", ("Madagascar", "Oman", "Bulgaria")),
    ("md", "Moldova", ("Romania", "Andorra", "Chad")),
    ("mt", "Malta", ("Monaco", "Poland", "Switzerland")),
    ("mc", "Monaco", ("Indonesia", "Poland", "Singapore")),
    ("ad", "Andorra", ("Romania", "Moldova", "Spain")),
    ("sm", "San Marino", ("Vatican City", "Argentina", "Estonia")),
    ("va", "Vatican City", ("San Marino", "Switzerland", "Malta")),
    ("li", "Liechtenstein", ("Haiti", "Luxembourg", "Monaco")),
    ("ru", "Russia", ("Netherlands", "Slovakia", "Serbia")),

    # Americas & Caribbean
    ("us", "United States", ("Liberia", "Malaysia", "Chile")),
    ("ca", "Canada", ("Peru", "Switzerland", "Austria")),
    ("mx", "Mexico", ("Italy", "Spain", "Iran")),
    ("br", "Brazil", ("Argentina", "Portugal", "Colombia")),
    ("ar", "Argentina", ("Uruguay", "Greece", "Guatemala")),
    ("cl", "Chile", ("Czechia", "Cuba", "Panama")),
    ("co", "Colombia", ("Venezuela", "Ecuador", "Romania")),
    ("pe", "Peru", ("Canada", "Austria", "Switzerland")),
    ("ec", "Ecuador", ("Colombia", "Venezuela", "Bolivia")),
    ("ve", "Venezuela", ("Colombia", "Ecuador", "Bolivia")),
    ("bo", "Bolivia", ("Ghana", "Lithuania", "Ethiopia")),
    ("py", "Paraguay", ("Netherlands", "Croatia", "Luxembourg")),
    ("uy", "Uruguay", ("Argentina", "Greece", "Honduras")),
    ("gy", "Guyana", ("South Africa", "Jamaica", "Suriname")),
    ("sr", "Suriname", ("Guyana", "Belize", "Bolivia")),
    ("cu", "Cuba", ("Puerto Rico", "Philippines", "Chile")),
    ("jm", "Jamaica", ("South Africa", "Guyana", "Bahamas")),
    ("ht", "Haiti", ("Liechtenstein", "Dominican Republic", "Panama")),
    ("do", "Dominican Republic", ("Panama", "Haiti", "Costa Rica")),
    ("pa", "Panama", ("Dominican Republic", "Chile", "Costa Rica")),
    ("cr", "Costa Rica", ("Thailand", "Panama", "Cuba")),
    ("gt", "Guatemala", ("Argentina", "Honduras", "El Salvador")),
    ("hn", "Honduras", ("El Salvador", "Nicaragua", "Argentina")),
    ("sv", "El Salvador", ("Honduras", "Nicaragua", "Guatemala")),
    ("ni", "Nicaragua", ("Honduras", "El Salvador", "Argentina")),
    ("bz", "Belize", ("Guatemala", "Honduras", "Haiti")),
    ("bs", "Bahamas", ("Barbados", "Jamaica", "Saint Lucia")),
    ("bb", "Barbados", ("Bahamas", "Saint Lucia", "Trinidad and Tobago")),
    ("tt", "Trinidad and Tobago", ("Jamaica", "Barbados", "Guyana")),
    ("lc", "Saint Lucia", ("Bahamas", "Barbados", "Palau")),

    # Africa
    ("eg", "Egypt", ("Iraq", "Syria", "Yemen")),
    ("za", "South Africa", ("Kenya", "Jamaica", "Guyana")),
    ("ke", "Kenya", ("Tanzania", "Uganda", "South Sudan")),
    ("ng", "Nigeria", ("Pakistan", "Saudi Arabia", "Ghana")),
    ("ma", "Morocco", ("Vietnam", "Turkey", "Tunisia")),
    ("tn", "Tunisia", ("Turkey", "Morocco", "Algeria")),
    ("dz", "Algeria", ("Pakistan", "Tunisia", "Nigeria")),
    ("et", "Ethiopia", ("Ghana", "Bolivia", "Cameroon")),
    ("gh", "Ghana", ("Senegal", "Cameroon", "Bolivia")),
    ("sn", "Senegal", ("Cameroon", "Mali", "Ghana")),
    ("cm", "Cameroon", ("Senegal", "Ghana", "Guinea")),
    ("ci", "Ivory Coast", ("Ireland", "Italy", "India")),
    ("tz", "Tanzania", ("Kenya", "Namibia", "DR Congo")),
    ("ug", "Uganda", ("Kenya", "Zimbabwe", "Angola")),
    ("rw", "Rwanda", ("Tanzania", "Botswana", "Gabon")),
    ("bw", "Botswana", ("Estonia", "Namibia", "Lesotho")),
    ("na", "Namibia", ("Tanzania", "DR Congo", "Zambia")),
    ("zw", "Zimbabwe", ("Mozambique", "South Africa", "Kenya")),
    ("zm", "Zambia", ("Zimbabwe", "Kenya", "Cameroon")),
    ("mz", "Mozambique", ("Zimbabwe", "South Africa", "Angola")),
    ("mg", "Madagascar", ("Oman", "Belarus", "Benin")),
    ("ao", "Angola", ("Mozambique", "Uganda", "Papua New Guinea")),
    ("cd", "DR Congo", ("Tanzania", "Namibia", "Congo")),
    ("sd", "Sudan", ("Jordan", "Kuwait", "United Arab Emirates")),
    ("ly", "Libya", ("Kenya", "Afghanistan", "Azerbaijan")),
    ("so", "Somalia", ("Micronesia", "Vietnam", "Palau")),
    ("mu", "Mauritius", ("Seychelles", "Gabon", "Sierra Leone")),
    ("sc", "Seychelles", ("Mauritius", "South Africa", "Comoros")),

    # Oceania
    ("au", "Australia", ("New Zealand", "Fiji", "United Kingdom")),
    ("nz", "New Zealand", ("Australia", "Fiji", "Iceland")),
    ("fj", "Fiji", ("Australia", "New Zealand", "Tuvalu")),
    ("pg", "Papua New Guinea", ("Timor-Leste", "Angola", "Samoa")),
    ("ws", "Samoa", ("Tonga", "Fiji", "Taiwan")),
    ("to", "Tonga", ("Switzerland", "Georgia", "Samoa")),
    ("pw", "Palau", ("Bangladesh", "Japan", "Kazakhstan")),
    ("fm", "Micronesia", ("Somalia", "Palau", "Honduras")),
]


def _build_flag_questions() -> List[Dict]:
    questions: List[Dict] = []
    for idx, (code, name, distractors) in enumerate(_FLAG_SPECS, start=1):
        # Deterministic option position so correct answers are evenly distributed across A/B/C/D
        ans_idx = (idx * 7 + ord(code[0]) + ord(code[1])) % 4
        opts = list(distractors)
        opts.insert(ans_idx, name)
        questions.append(
            {
                "id": f"fl-{idx}",
                "text": "Which country does this flag belong to?",
                "flagCode": code,
                "flagEmoji": _code_to_emoji(code),
                "options": opts,
                "answerIndex": ans_idx,
            }
        )
    return questions


FLAG_QUESTIONS: List[Dict] = _build_flag_questions()
