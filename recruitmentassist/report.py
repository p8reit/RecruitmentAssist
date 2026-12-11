import re

REGISTRATION = re.compile(r'\[([^\]\n]+)\]\(https://evewho\.com/character/(\d+)(?:\s+"[^"]*")?\)', re.I)


def registration(text):
    if ' Registered ' not in text:
        return None
    left, right = text.split(' Registered ', 1)
    a, b = REGISTRATION.findall(left), REGISTRATION.findall(right)
    if len(a) != 1 or len(b) != 1:
        return None
    return (int(a[0][1]), a[0][0]), (int(b[0][1]), b[0][0])


def report(corporation, main, username, alts, reason, historical=(), *, current_known=True):
    def clean(value):
        return ' '.join(str(value).split()).replace(chr(96), "'")
    names = sorted({clean(n) for n in alts if n.casefold() != main.casefold()}, key=str.casefold)
    previous = sorted({clean(n) for n in historical if n.casefold() not in {x.casefold() for x in [main, *names]}}, key=str.casefold)
    lines = [f'{clean(corporation)} is rejecting an application from {clean(main)}. {clean(reason)}', '', '**Main:**', clean(main), '', '**Discord:**', clean(username), '', '**Alts:**', *(names or ['None currently registered' if current_known else 'Current ownership unknown'])]
    if previous:
        lines += ['', '**Historical associations (not current ownership):**', *previous]
    return '\n'.join(lines)
