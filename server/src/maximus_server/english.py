"""Whether a sentence can be read here at all, and a "no" in other languages.

The rules in :mod:`maximus_server.refusals` read English. In any other language they find no "no", which
looks the same as if nobody had said one. So a sentence counts as an order only if most of its words are
known. These lists may be too short: then the person is asked once more.
"""

from __future__ import annotations

import re

from .rules import plain
from .verbs import BASE


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


#: The commonest words of English, and those that people use for a computer.
_KNOWN = _words(
    """
a about above accept across act actually add address after afterwards again ago agree ahead alarm album alex
alice all allow almost along already also although always am among amount an ana and animation anna annotate
another answer any anybody anymore anyone anything anyway app application apply appointment approve approved
april archive archived are area around arrow article as ask asked assign assigned assignee at attach
attachment attend audio august aunt automatic available away awesome axis baby back background backup bad
badge balance bank banner bar bars basically basket battery be because become bed been before began begin
behind being believe bell below ben beside best better between big bigger bill bin birthday bit black blank
block blog blue bluetooth board bob body bold book booked booking bookmark border boss both bottom bought
box boy bracket branch bread break bright brightness bring broken brother brought brown browser brush budget
budgets bug build bullet bus business busy but button buttons buy by bye cake calculator calendar call
called calls came camera can canceled cancelled canvas capital car card cards care cart case cat cats cell
cells center centre change changed changes channel chapter chart charts chat cheap check checkbox checked
checkout cheers child children chinese choose christmas circle city class clean clear click client clients
clip clock clone close closed closer cloud code coffee cold colleague color colors colour colours column
columns come comes comma comment comments commit company compare compose computer condolences conference
confirm congratulations connect connection contact contacts content continue control conversation cookie
cookies cool copied copy corner correct cost could count country couple coupon course cover create crop
customer customers cut daily dark data date dates daughter david day days deadline deal dear december decide
decline decrease deep default delay delivery demo deny deploy design desk desktop details dial dialog did
different digit dinner direct direction directory disable disappear disconnect discount disk display divide
do doc doctor document documents does dog doing dollar dollars donate done door double down downloads draft
drafts drag draw drawing drink drive drop due duplicate during dutch each earlier early earth east easy edit
editor eight either eject eleven else elsewhere email emails emma emoji empty enable end ends engineering
english enlarge enough enter entire entry equal eraser error etc euro euros even evening event events ever
every everybody everyone everything exact exactly example excel except exchange exit expand expense expenses
export extra eye face fact fair family far fast faster father favorite favourite fax feature february fee
feedback feel few field fields fifteen fifth fifty figure file files fill film filter final finally finance
find fine finger finish finished fire first fit five fix flag flagged flight flights flip floor folder
folders follow following font food footer for forecast forget form format forms formula forty forward
forwarded found four fourth free freeze french friday friend friends from front frozen full fun function
funny further game garden gate gave german get gets getting gift girl give given gives glass go goes going
gone good goodbye got grammar grandma grandpa graph gray great green grey grid group groups grow guess guest
guests guide had half hall hand hands hang happen happened happy hard has have having he head header heading
headline headphones hear heard heart heavy height hello help her here hers hey hi hide high higher highlight
him hindi his history hit hold holiday home honestly hope hopefully hospital hot hotel hour hours house how
however hr hundred husband i i'd i'll i'm i've icon idea if image images important in inbox include increase
indeed info information insert inside installer instantly instead into invitation invite invited invites
invoice invoices is issue it it's italian italic item items its itself january japanese job john join joined
july june junk just keep kept key keyboard keys kid kids kind kitchen knew know known korean lab label
labels language laptop large larger last late later latest laundry laura law layer layers lead learn least
leave leaving left legal legend less lesson let let's letter letters level library life light like likes
line lines link links lisa list lists literally little live load local location lock log log-in login logo
logout long longer look looking looks lose loss lost lot lots loud love lovely low lower lowercase lunch
machine made mail mails main make makes making man manager many map march margin mark market marketing mary
match math matter max may maybe me mean means meet meeting meetings member members memo menu merge merged
message messages met microphone middle might mike milk million mind mine minimize minus minute minutes miss
missing misspelled mode model mom monday money month monthly months more morning most mother mouse move
moved movie movies much mum music must mute muted my myself name named names near nearly need needed needs
network never new news newsletter next nice night nine nobody noise none noon normal north not note notebook
notes nothing notice notification notifications november now number numbers october of off offer office
offline often oh ok okay old older on once one ones online only open opened opens ops option options or
orange order ordered ordering orders original other others our ours out outside over owed own pack package
page pages paid paint panel paper paragraph parcel parent parents park part party pass passed passport
password past paste path paul pause pay payment pdf pen pencil people per percent perfect perhaps person
peter phone photo photos pick picture pictures pie piece pin pink pinned pivot place plan plane plans play
playlist please plus pm podcast point police poll popup portuguese position possible post posted posting
postpone posts power premium presentation press pretty previous price prices print printer priority private
probably problem product profile profit program progress project projects public publish published
publishing pull punctuation purchase purple push put quantity quarter quarterly question questions queue
quick quickly quiet quit quite quote quotes radio rain raise ran rather reach read ready real really reason
rebase reboot receipt recent recipe record recorder recording red redo reduce reel refresh refund regards
reject rejected reload remember remind reminder rename repeat replace reply reply-all replying report
reports request resend reservation reserve reset resize respond rest restart restaurant restore result
results return revenue review rice rid right ring road room rooms rotate round row rows rule run running
safari said salary sale sales salmon sam same sample sarah saturday saw say says scale scan schedule school
score screen screenshot scroll search seat seats second seconds section see seem seen select selected
selection sell sending sends sent sentence sentences september series serious server set sets setting
settings setup seven several shadow shall shape sharing she sheet sheets shelf shift ship shipping shirt
shoes shop shopping short shorten should show showed shows shut side sidebar sign signature signup simple
since sincerely single sister site six size skip sleep slide slides slot slow slower small smaller smile so
social sofa some somebody someone something sometimes son song songs soon sorry sort sound source south
space spam spanish speak speaker speed spell spelling spend split sport spreadsheet spring stack staff stand
star starred start started status stay step steps still stop stopped store story straight street strong
student style subject subscribe subscription such suggest sum summary summer sun sunday support sure swap
switch sync tab table tables tag take taken talk tall task tasks tax tea teacher team tell template ten
terms test text than thank thanks that that's the theater their theirs them theme then there there's these
they they're thing things think third thirteen thirty this those thought thousand three through thumbnail
thursday ticket tickets tidy tie till time timer times tip title titles to today together told tom tomorrow
tone tonight too took tool top topic total totally touch town track train transaction transfer translate
trash travel tree trend trial trip true try tuesday turn tv tweet twelve twenty twice two type typing typo
typos uncle under underline undo unfollow uninstall unless unlock unmute unread unsubscribe until up update
updates upgrade upload upper uppercase urgent us use used user using usual vacation value values version
very via video videos view views visa visit voice volume voucher wait waiting wake walk wall want wanted
wants warm warning was watch water way we we'll we're we've weather web website wednesday week weekend
weekly weeks welcome well went were west what what's when where whether which while white who whole whose
why wide width wife wifi will win window windows wine winter wish wishlist with within without woman won
word words work working works world would wrap write wrong wrote yeah year yearly years yellow yes yesterday
yet you you'll you're you've young your yours yourself zero zip zoom
"""
)
#: "No" and "not" in sentences that are otherwise English. None of them is an English word.
_FOREIGN_NO = _words(
    """
nicht nichts kein keine keinen keiner nein niemals nie noch pas jamais não nao nunca jamás jamas tampoco
todavía todavia niet geen nooit nog nee inte ikke aldrig nigdy jeszcze nie nem değil degil hayır hayir yok
jangan tidak bukan belum đừng không chưa nahi nahin nahī huwag nesmíš ještě ännu älä
"""
)
#: Written as in English and in many other languages, so they say nothing about which one this is.
_ANYWHERE = _words("no ok okay a in so an me")
_ENDINGS = re.compile(r"(?:'s|s'|n't|'ll|'re|'d|es|s|ed|d|ing|er|ly)$")
_LATIN = re.compile(r"^[a-z0-9_'.-]+$")


def _is_known(word: str) -> bool:
    if word in _KNOWN or word in BASE:
        return True
    stem = _ENDINGS.sub("", word)
    return (
        stem in _KNOWN
        or f"{stem}e" in _KNOWN
        or (len(stem) > 3 and stem[-1] == stem[-2] and stem[:-1] in _KNOWN)
    )


def is_readable(sentence: str) -> bool:
    """Whether this is English as far as anybody can tell, with no word for "no" from elsewhere."""
    listed = sentence.split()
    # A word in capitals in the middle is a name, or a noun in German. Neither says anything.
    says = [plain(word) for at, word in enumerate(listed) if at == 0 or not word[:1].isupper()]
    words = [w for part in says for w in part.split() if w not in _ANYWHERE and not w[:1].isdigit()]
    if set(plain(sentence).split()) & _FOREIGN_NO:
        return False
    if any(not _LATIN.match(word) and not _is_known(word) for word in words):
        return False
    known = sum(map(_is_known, words))
    return 2 * known >= len(words) and (known > 0 or not words)


#: Said alone, a yes to what we asked. A list that is too short costs a question.
_YES_ELSEWHERE = _words(
    """
ja jawohl jep klar genau gern gerne sí si claro vale dale oui ouais bien sûr d'accord sim isso certo
certamente da hai tak jasne dobrze evet tamam tabii ano jo joo igen haan ji iya ya oo okej да ага
конечно хорошо давай はい うん ええ お願いします 是 是的 对 好 好的 可以 行 嗯
네 예 응 좋아 हाँ हां जी نعم أجل اي כן vâng ใช่ ครับ ค่ะ
bitte por favor please svp danke gracias merci obrigado obrigada grazie takk tack
"""
)
_NO_ELSEWHERE = _words(
    """
nein nee nö non não nao niet nej nei nie нет не ne
hayır hayir いいえ いや だめ 不 不要 不用 别 不是 不行 아니 아니요
아니오 नहीं मत لا לא không đừng tidak jangan ไม่ ei nem
"""
)


def is_yes_elsewhere(text: str) -> bool:
    """Whether an answer is nothing but a yes in another language."""
    words = plain(text).split()
    polite = {"bitte", "por", "favor", "please", "svp", "danke", "gracias", "merci"}
    return bool(set(words) - polite) and set(words) <= _YES_ELSEWHERE | {"por"}


def is_no_elsewhere(text: str) -> bool:
    """Whether an answer holds a "no" in another language."""
    return bool(set(plain(text).split()) & (_NO_ELSEWHERE | _FOREIGN_NO))
