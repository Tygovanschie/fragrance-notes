"""The open perfume database: built from the product facts that users share (POST /facts).

Every rebuild (see app.catalog_loop) does three things, all with the standard library:

1. Clean up: brand and name are compared as "keys" without case, accents, punctuation, the brand's own
   words ("Emporio Armani Stronger With You" at one shop is "Stronger With You" at another) or filler
   words. Brand spellings are merged ("Yves Saint Laurent" = "YSL", "Christian Dior" = "Dior").
2. Match: facts become one perfume when they share brand + name + concentration (+ men/women when a
   shop says so), or the same barcode. A fact with no concentration, or no men/women, joins the single
   concentration or men's/women's version if there is exactly one.
3. Combine: every value counts the distinct shops that state it. A note, family or men/women value is
   "confirmed" once CONFIRM_SHOPS different shops agree; one shop alone can be wrong (Douglas, for
   example, sometimes shows two different note lists for one perfume). Perfumes with contradictions
   are flagged for review.

Open Beauty Facts (obf.py) is read as one more source: barcodes, brands, names and sizes, no notes.

Notes are compared in the language the shop wrote them in ("Ceder" and "Cedar" are still two notes);
translating them to one name is a later step.

The result is the table `catalog`, published under the Open Database License (ODbL) when exported.
"""
import hashlib
import os
import json
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict

import obf

CONFIRM_SHOPS = 2
PAGE_CONFIRMED = int(os.environ.get("PAGE_MIN_CONFIRMED", "3"))   # confirmed notes for a page (as pages.py, gate.py)

# Brand spellings that mean the same house. Keys and values are normalised brand keys (see brand_key).
BRAND_ALIASES = {
    "giorgio armani": "armani", "emporio armani": "armani", "armani prive": "armani", "ea": "armani",
    "armani beauty": "armani",
    "yves saint laurent": "ysl", "saint laurent": "ysl",
    "christian dior": "dior", "maison christian dior": "dior",
    "rabanne": "paco rabanne",
    "boss": "hugo boss", "hugo": "hugo boss",
    "maison francis kurkdjian": "mfk", "francis kurkdjian": "mfk",
    "dolce gabbana": "dolce gabbana", "d g": "dolce gabbana",
    "jean paul gaultier": "jpg", "gaultier": "jpg", "j p gaultier": "jpg", "jp gaultier": "jpg",
    "calvin klein": "ck",
    "viktor rolf": "viktor rolf",
    "by kilian": "kilian", "kilian paris": "kilian",
    "jo malone london": "jo malone",
    "maison martin margiela": "maison margiela", "replica": "maison margiela",
    "initio prives": "initio", "initio parfums prives": "initio",
    "roja dove": "roja", "roja parfums": "roja",
    "officina profumo farmaceutica di santa maria novella": "santa maria novella",
    "penhaligons": "penhaligon s",
    "editions frederic malle": "frederic malle", "editions de parfums frederic malle": "frederic malle",
    "floris london": "floris",
    "le bon parfumeur": "bon parfumeur",
    "ralph lauren": "ralph lauren", "polo ralph lauren": "ralph lauren",
    "lancome": "lancome",
    "narciso rodriguez": "narciso rodriguez",
    "lataffa lattafa": "lattafa", "lattafa100ml": "lattafa", "benetton united": "benetton",   # as typed in Open Beauty Facts
    "carolina herrera": "carolina herrera",
    "tom ford": "tom ford", "tom ford private blend": "tom ford",
    "mont blanc": "montblanc", "lataffa": "lattafa",
}
# Words in a brand name that don't tell houses apart.
BRAND_FILLER = {"parfums", "parfum", "perfumes", "perfume", "paris", "fragrances", "fragrance", "cosmetics",
                "beauty", "les", "de", "the", "and", "et"}
# Gender words in a name, folded to one form so "Pour Homme" and "for Men" match.
MALE_WORDS = {"homme", "hommes", "men", "man", "him", "uomo", "hombre", "herren", "heren", "mannen"}
FEMALE_WORDS = {"femme", "femmes", "women", "woman", "her", "donna", "mujer", "damen", "dames", "vrouwen"}
NAME_FILLER = {"pour", "for", "voor", "fur", "per", "para", "spray", "vapo", "vaporisateur", "natural", "the"}
# Promotion and packaging words that shops put behind the name ("Stronger With You Intensely - Summer Deal",
# "Libre - Rechargeable", "Bleu Byzantin (Travel)"). Without a barcode they would split one perfume in two, so
# name_key ignores them at the end of a name, and the displayed name drops them.
PROMO_TAIL = re.compile(r"[\s,]*[-–(\[/]?\s*\b(?:summer deal|winter deal|black friday deal|deal|actie|aanbieding|"
                        r"rechargeable|refillable|refill|recharge|navulbaar|nachfullbar|nachfüllbar|"
                        r"travel(?: size| spray| edition)?|new in box|brand new|tester|gift ?set|coffret|"
                        r"parf[uü]m(?:[uü])? seti|seti|(?:handtas|tas|reis)?verstuiver|purse spray|kopen)\b\s*[)\]]?\s*$", re.I)
# Collection names that some shops put in front of the name and others leave out ("Signature Fragrances Ombré
# Leather" at Douglas, "Ombré Leather" at Tom Ford): name_key and the displayed name leave them out.
LINE_PREFIX = {"tom ford": re.compile(r"^\s*(?:signature fragrances?|signature collection|private blend(?: fragrances?| collection)?)\b[\s:–-]*", re.I)}


def strip_line(name, bkey):
    """"Signature Fragrances Ombré Leather" -> "Ombré Leather" (Tom Ford); never empties a name."""
    rx = LINE_PREFIX.get(bkey)
    rest = rx.sub("", str(name or "")) if rx else str(name or "")
    return rest if re.search(r"\w", rest) else str(name or "")
# Sub-brand words that shops leave in front of the name without the house itself ("Emporio Stronger With You",
# "Giorgio Stronger With You", "EA STRONGER WITH YOU"); the displayed name leaves them out. Only these: in
# "Armani Code", "Narciso Poudrée" or "Cerruti 1881 Black" the house word is part of the perfume's name.
# "YSL Mon Paris", "Paco Rabanne Invictus", "Mont Blanc Legend": the house in a spelling the shop's brand field doesn't have.
ORPHAN_PREFIX = {"armani": {"emporio", "giorgio", "ea"}, "ysl": {"ysl"}, "paco rabanne": {"paco", "rabanne"},
                 "montblanc": {"mont", "blanc", "montblanc"}, "lattafa": {"lattafa"}}
# The same name for men and women in shops, where the house itself has two names: (house, name key, gender) -> name.
SHOWN_AS = {("versace", "eros", "f"): "Eros Pour Femme"}
# chanel.com puts how it smells behind the name ("N°22 Bloemig - Poederig - Aldehydeachtig").
SCENT_TAIL = re.compile(r"(?:^|\s+)\w+ig(?:\s+-\s+(?:\w+ig|fris))+\s*$", re.I)


def fact_name(name, conc):
    """A shop's name without its scent description and without a concentration it already gives apart ("Bright Crystal
    Parfum", parfum); "… Le Parfum" is part of the name. "" when only a description is left."""
    s = SCENT_TAIL.sub("", str(name or ""))
    return re.sub(r"(?<!\ble)\s+parfum\s*$", "", s, flags=re.I) if conc == "parfum" else s


def strip_promo(name):
    """"Libre - Rechargeable" -> "Libre"; repeated for "… Refillable - Summer Deal". Never empties a name."""
    s = str(name or "")
    while (t := PROMO_TAIL.sub("", s).strip()) != s and re.search(r"\w", t):
        s = t
    return s
# Product words that are no name on their own ("WhatsApp Perfume" stays, not "Perfume").
PRODUCT_WORDS = {"perfume", "perfumes", "parfum", "parfume", "fragrance", "cologne", "kolonya", "deodorant", "deo",
                 "body", "mist", "spray", "eau", "edp", "edt", "edc"}
NOTE_FILLER = {"accord", "accoord", "akkoord", "akkord", "accordo", "acorde", "note", "notes", "noot", "noten",
               "accords", "akkoorden", "ackord", "noter", "toner", "geurnoot", "geurnoten", "notities", "nuances", "facetten", "touch", "vleugje"}
# Words that describe a note without making it another note: "Transparant Frangipani Akkoord", "Indiase
# Patchouli", "Italiaanse Bergamot", "Zachte Muskus" are frangipani, patchouli, bergamot and musk. (Words that do
# make another note, like "roze" peper or "witte" musk, are in NOTE_WORDS as their own note.)
NOTE_DESCRIPTORS = {
    "transparant", "transparante", "transparent", "transparente", "zacht", "zachte", "soft", "fris", "frisse",
    "licht", "lichte", "light", "donker", "donkere", "dark", "warm", "warme", "sensueel", "sensuele", "sensual",
    "romig", "romige", "creamy", "rijk", "rijke", "rich", "edel", "edele", "kostbaar", "kostbare", "precious",
    "natuurlijk", "natuurlijke", "natural", "verse", "vers", "zonnig", "zonnige", "sprankelend", "sprankelende",
    "sparkling", "bruisend", "bruisende", "intens", "intense", "diep", "diepe", "deep", "levendig", "levendige",
    "italiaans", "italiaanse", "italian", "calabrisch", "calabrische", "calabrian", "siciliaans", "siciliaanse",
    "sicilian", "indiaas", "indiase", "indian", "indonesisch", "indonesische", "indonesian", "haitiaans",
    "haitiaanse", "haitian", "bulgaars", "bulgaarse", "bulgarian", "turks", "turkse", "turkish", "egyptisch",
    "egyptische", "egyptian", "marokkaans", "marokkaanse", "moroccan", "toscaans", "toscaanse", "tuscan",
    "florentijns", "florentijnse", "madagaskar", "madagascar", "mexicaans", "mexicaanse", "mexican", "tahitiaans",
    "tahitiaanse", "tahitian", "virginia", "atlas", "provencaals", "provencaalse", "frans", "franse", "french",
    "absolue", "absolute", "essentie", "essence", "extract", "olie", "oil", "huile", "infusie", "infusion",
    "bloem", "bloemen", "flower", "flowers", "blad", "bladeren", "leaf", "leaves",
    "pure", "puur", "absoluut", "absolu", "echte", "echt", "real", "arabische", "arabisch", "arabian", "australisch",
    "australische", "australian", "blauwe", "blauw", "exclusief", "exclusieve", "geroosterde", "geroosterd",
    "roasted", "gekarameliseerde", "gekarameliseerd", "caramelized", "vulkanische", "vulkanisch", "volcanic",
    "venezolaanse", "venozolaanse", "xxl", "uit", "amalfi", "leerachtige", "leerachtig", "maritiem", "maritieme",
    "grand", "vert", "zand", "coeur", "kostbare", "essences", "houtachtige", "houtachtig", "sensuele", "witte",
}
# Things shops list as a note that aren't one ("Bovenlichaam" from a description, a lone "Noot").
NOTE_JUNK = {"white", "fresh spicy", "white chypre", "saftiga nyanser", "med sina friska", "helado", "verdee", "limpio", "at last",
             "femininity", "radiant", "clean", "salta", "tonen", "sensuele", "bovenlichaam", "lichaam", "huid", "skin", "body", "geur", "scent", "parfum", "perfume", "fragrance"}
# Words in front of a note that don't change it: "compositie van zure kersen" (Notino) = "zure kersen".
NOTE_PREFIX = re.compile(r"^(?:compositie|composition|trio|duo|combinatie|combination|melange|mix|blend|accord|akkoord|akkord)"
                         r"(?: (?:van|of|de|d|di|von|aus))? ")

# One note in several languages, so shops in different languages confirm each other ("Kastanjes" at Douglas,
# "Kastanje" at Notino, "Chestnut" in English). Variants are written as plain() makes them (lowercase, no accents)
# and without NOTE_FILLER words. Only real translations: "geglazuurde kastanje" (glazed chestnut) stays its own note.
# Fragrance families use the same table (Douglas "Kruidig", Notino "specerijen").
NOTE_WORDS = """
vanilla: vanille | vanilla | vainilla | vaniglia | baunilha | wanilia | vanilj | vanillin | vaniljtinktur | vaniljextrakt fran madagaskar | vaniljextrakt fran | vanilla tincture india | vanilla tincture | vanillemischung | black vanilla | zwarte vanille | black vanilla husk | vanilla pod | vanilla blend | vanillin vanilla | vanilje | vanilla from madagascar | vanilla from
tonka bean: tonkaboon | tonka boon | tonkabonen | tonka bonen | tonka | tonkabohne | tonka bohne | feve tonka | feve de tonka | haba tonka | fava tonka | tonka bean | tonka beans | tonka be | tonkabona | tonkabonor | tonkaackord | tonkabonne
chestnut: kastanje | kastanjes | chestnut | chestnuts | kastanie | kastanien | chataigne | marron | castana | castagna
glazed chestnut: geglazuurde kastanje | geglazuurde kastanjes | gekristalliseerde kastanje | gekristalliseerd kastanje | glazed chestnut | glazed chestnuts | marron glace | marrons glaces | kandierte kastanie | castagna candita
bourbon vanilla: bourbon vanille | bourbonvanille | bourbon vanilla | vanille bourbon | vanilla bourbon | vainilla bourbon | bouron | bourbon
frangipani: frangipani | frangipanier | plumeria | frangipane bloem
lavender: lavendel | lavender | lavande | lavanda | diva lavendar heart | blue lavender | lavander | explosion av lavender | lavendelekstrakt | black lavender
cinnamon: kaneel | cinnamon | zimt | cannelle | canela | cannella | cinnamon bark | kanel
sage: salie | sage | salbei | sauge | salvia | toppnoter salvia | salvie
pepper: peper | peperkorrel | peperkorrels | pepper | peppercorn | peppercorns | pfeffer | poivre | pimienta | pepe | pimenta | pepperwood | pepper wood | peperhout
pink pepper: roze peper | roze peperkorrel | roze peperkorrels | pink pepper | pink peppercorn | pink peppercorns | rosa pfeffer | rosa pepper | baies roses | poivre rose | pimienta rosa | pepe rosa | rosepeppar | pink pepper jungle | rosapeppar
black pepper: zwarte peper | black pepper | schwarzer pfeffer | poivre noir | pimienta negra | pepe nero | svartpeppar
cardamom: kardemom | kardemon | cardamom | kardamom | cardamome | cardamomo | kardemumma | cardamon | magnetisk kardemumma
juniper: jeneverbes | jeneverbessen | jenever | jeneverstruik | juniper | juniper berry | juniper berries | wacholder | wacholderbeere | genievre | baies de genievre | enebro | ginepro | wacholderbeeren | enebar | enbar
ginger: gember | ginger | ingwer | gingembre | jengibre | zenzero | ginger red | ingefara
bergamot: bergamot | bergamotte | bergamota | bergamotto | calabrian bergamot | calabrian bergamot heart | bergamot heart | bergamotto di calabria | bergamot italy | bergmargot | bergamott | italiensk bergamott | sprudlande bergamott | бергамот | toppnoter italiensk bergamott | white bergamot | vert de bergamote | de bergamote
lemon: citroen | lemon | zitrone | citron | limon | limone | lemon primofiore | siciliansk citron | citron of diamante | diamante citron | primofiore citron | primofiore citroen | limone primo fiore | citroenboom | lemon peel | citroenschil
mandarin: mandarijn | mandarin | mandarine | mandarina | mandarino | mandarin yellow | mandarin juice natsource | manderijn | mandarin orange | tangerine | kruidige mandarijn
orange: sinaasappel | oranje | orange | naranja | arancia | sweet orange | apelsin | orange zest
grapefruit: grapefruit | pompelmoes | pamplemousse | pomelo | pompelmo | pink grapefruit | grapefrukt
apple: appel | apple | apfel | pomme | manzana | mela | red apple | japanese apple
pear: peer | pear | birne | poire | pera | williams pear | crispy pear | pear flesh | pare | green pear | rijpe peer | paronjuice | paronsorbet | pear sorbet | juicy pear | paron | white pear
peach: perzik | peach | pfirsich | peche | melocoton | pesca | white peach | fersken
cherry: kers | kersen | cherry | cherries | kirsche | kirschen | cerise | cereza | ciliegia | black cherry | sweet cherry | svart korsbar | black cherry
sour cherry: zure kers | zure kersen | sour cherry | sour cherries | sauerkirsche | griotte | guinda | amarena | cherry plum
blackcurrant: zwarte bes | zwarte bessen | blackcurrant | black currant | cassis | schwarze johannisbeere | grosella negra | ribes nero | blackcurrant syrup | cassis syrup | sirop de cassis | svarta vinbar | blackcurrant liqueur | zwarte bessenlikeur | svartvinbar | solbar | currant | black current
raspberry: framboos | frambozen | raspberry | himbeere | framboise | frambuesa | lampone | juicy raspberry | raspberry sorbet | raspberry cashmere | pink raspberry | white raspberry
pineapple: ananas | pineapple | pina | ananasackord | ananasblad | ananas ackord
coconut: kokos | kokosnoot | kokoshout | coconut | kokosnuss | noix de coco | coco | cocco | kokosnot | coconut wood | kokospalmbloem | coconut water | kokoswater | creme de coconut
passion fruit: passievrucht | maracuja | passion fruit | passionsfrucht | fruit de la passion | fruta de la pasion | frutto della passione | passionsfrukt | passionfruit
rose: roos | rozen | rose | roses | rosa | rosen | rozenblaadjes | red roses | ros | mei roos | rose buds | damask rose | rozenwater | honungsros | green rosebuds | damascenaroos | damastroos | rose damascena | may rose | rose of may | rose de mai | meiroos | provence rose | grasse rose | white rose | red rose | rose attar | tincture of rose | rose lmr | rose essential lmr
jasmine: jasmijn | jasmine | jasmin | jazmin | gelsomino | jasmine petals | jasmine morning | white jasmine | jasminknopp | jasminackord | stephanotis jasmine | jasmijn grandiflorum | jasmine grandiflorum | jasmine grandiflorum super | jasmin grandiflorum
orange blossom: oranjebloesem | oranje bloesem | oranjebloem | sinaasappelbloesem | sinaasappelboom bloesem | orange blossom | orangenblute | orangenbluete | fleur d oranger | azahar | fiori d arancio | fiore d arancio | apelsinblom | apelsinblomma | tunesische oranjebloesem | afrikaanse sinaasappelbloesem | african orange flower | afrikaanse oranjebloesem | african orange blossom | appelsinblomst
tuberose: tuberoos | tuberose | tuberosa | tubereuse | salty tuberose | tuberos | tubercose
violet: viooltje | viooltjes | violet | veilchen | violette | violeta | violetta | viol | black violet
lily of the valley: lelietje van dalen | lily of the valley | maiglockchen | muguet | lirio de los valles | mughetto | lelietjes van dalen | liljekonvalj | mahonial | mahonia | nympheal | nymphealtm | mugane | liljekonvall | crisp lily of the valley
patchouli: patchoeli | patchouli | pachuli | patchouly | patchuli | pathouli | patchouli heart | white patchouli | javansk patchouli | javanese patchouli | patchouli bio | patchouli fran indonesien
vetiver: vetiver | vetivert | vetyver
sandalwood: sandelhout | sandalwood | sandelholz | bois de santal | santal | sandalo | sandeltra | sandelhout sri lanka | mysore sandalwood | gouden sandelhout | sandeltre | sandel
cedar: ceder | cederhout | cedar | cedarwood | zeder | zedernholz | cedre | bois de cedre | cedro | cedar wood | cedertra | cedertraolja | black cedars | atlasceder | virginiaans cederhout | virginian cedar | texas cedar | chinees cederhout | cederhout uit virginia | virginiaans ceder | red cedar | white cedar | chinese cedarwood | kinesiskt cedertra | sedertre | virginia zedernholz
oud: oud | oudh | agarwood | oudhout | adlerholz | bois d oud | oud wood | sallsynt oudtra | laotian oud | agartra
amber: amber | barnsteen | ambra | ambre | ambar | amberachtig | amberachtige | ambery | ambrato | aroma s van amber | ambarado | ambraackord | vegetal amber | mineral amber | white amber | wit amber | liquid amber | sensuell amber
musk: muskus | musk | moschus | musc | almizcle | muschio | muskustonen | mysk | musks | almizcles | helvetolide | serenolide | myskackord | mineral musk | skin musks | heart of musc | leichter moschus | velvet musk
leather: leer | leren | leather | leder | cuir | cuero | cuoio | leerachtig | leerachtige | leathery | ledrig | saffiano leather | vegetal leather | vegetable leather | white leather | solar leather | glodande laderackord | leathery opulence | suede leather
tobacco: tabak | tabaksbladeren | tabaksblad | tobacco | tabac | tabaco | tabacco | tobak | tobakkblomst | tobacco blossom | tobaksblomma
honey: honing | honey | honig | miel | miele | acacia honey | honung | white honey | honning
caramel: karamel | caramel | karamell | caramelo | caramello | melted caramel
coffee: koffie | coffee | kaffee | cafe | caffe | black coffee | kaffe | coffee resinoid
cocoa: cacao | cocoa | kakao | cocoa butter | cocoa bean
chocolate: chocolade | chocolate | schokolade | chocolat | cioccolato | chocola | choklad
almond: amandel | almond | mandel | amande | almendra | mandorla | mandelolja | rostade mandlar | amandelmelk | mandelmjolk | bittere amandel | bitter almond | candied almond | velvety almond | groene amandelen | gronn mandel | crispy gronn mandel
benzoin: benzoe | benzoine | benzoin | benjoin | benjui | benzoino | benzoin resinoid | bensoin | bensoeharts fran siam | benzoinresinoid | laos benzoe hars | benzoin crystals
incense: wierook | incense | weihrauch | encens | incienso | incenso | rokelse | rokelseackord | rokelsesackord | pyrogene incense
myrrh: mirre | myrrh | myrrhe | mirra | omumbiri myrrh | myrra
oakmoss: eikenmos | eiken mos | eikmos | oakmoss | oak moss | eichenmoos | mousse de chene | musgo de roble | muschio di quercia | mountain oak moss | evernyl | ekmossa | ekemose
mint: munt | mint | mintachtig | minty | minze | menthe | menta | groene munt | crushed mint | spicy mint | spearmint | aarmunt
violet leaf: viooltjesblad | viooltjesbladeren | vioolblaadjes | vioolblad | violet leaf | violet leaves | veilchenblatt | veilchenblatter | feuille de violette | feuilles de violette | hoja de violeta | foglia di violetta | violblad
toffee: toffee | karamelsnoep
suede: suede | daim | wildleder | gamuza | camoscio
melon: meloen | melon | melone | honeydew melon | honningmelon
guaiac wood: guaiac hout | guaiachout | guaiac wood | guajakholz | bois de gaiac | gaiac | guayaco | guaiaco | guaiacwood | gaiac wood | lignum vitae
amberwood: amberhout | amberwood | amber wood | bois ambre | bois ambres | ambery woods | ambery wood | amber woods | woody amber | norlimbanol | amberholz
basil: basilicum | basil | basilikum | basilic | albahaca | basilico | black basil | basilika
rosemary: rozemarijn | rosemary | rosmarin | romarin | romero | rosmarino
geranium: geranium | geranie | geranio | gourmand geranium | pelargonium
tea: thee | tea | tee | the | te | theeblaadjes | gront te | jasmine tea | black lapsang tea | green tea | black tea | jasmijnthee | groene thee | zwarte thee | the vert | the noir | fruity tea
saffron: saffraan | saffron | safran | azafran | zafferano | saffran
clove: kruidnagel | kruidnagels | clove | cloves | nelke | gewurznelke | clou de girofle | clavo | chiodi di garofano
nutmeg: nootmuskaat | nutmeg | muskatnuss | noix de muscade | nuez moscada | noce moscata | muskotnot | muskot
maple syrup: ahornsiroop | maple syrup | ahornsirup | sirop d erable | jarabe de arce | sciroppo d acero
iris: iris | irissen | irisbloem | iriswortel | orris | orriswortel | orris root | iris pallida | racine d iris | iriswurzel | giaggiolo | orris butter | orris germanica resinoid | orris wortel | orrissmor | orris concrete
neroli: neroli | neroliolie | neroli oil | neroli bigarade | neroli milk | neroli knop | rik neroli
petitgrain: petitgrain | petit grain
ylang ylang: ylang ylang | ylang | ilang ilang | ylangylang
magnolia: magnolia | magnolie
peony: pioen | pioenroos | pioenrozen | peony | peonies | pfingstrose | pivoine | peonia | chinese roze pioenroos | white peony | chinese pink peony | pion | peon | hvit peon | pink peony | petalia
freesia: fresia | freesia | freesie | pink freesia | lila freesia
lily: lelie | lelies | lily | lilies | lilie | lis | lys | giglio | orientalisk lilja | casablanca lily | woestijnlelie | red spider lily | lilje | lilja
water lily: waterlelie | water lily | nenuphar | seerose | ninfea | nymphea | nymphaea | nokkerose | nackros
lotus: lotus | lotusbloem | lotusblume | loto | lotosblute | lotusblomst | lotusblomma | lotus blossom
gardenia: gardenia | gardenie
osmanthus: osmanthus | osmanthe | osmanto
mimosa: mimosa | mimose
lilac: sering | seringen | lilac | flieder | lilas | lila
hyacinth: hyacint | hyacinth | hyazinthe | jacinthe | jacinto | giacinto | blue hyacinth
narcissus: narcis | narcissen | narcissus | narzisse | narcisse | narciso | daffodil | pasklilja
orchid: orchidee | orchideeen | orchid | orchidee noire | orquidea | orchidea | night blooming orchid | vanilla orchid | black orchid | svart orkide | orkide
honeysuckle: kamperfoelie | honeysuckle | geissblatt | chevrefeuille | madreselva | caprifoglio
heliotrope: heliotroop | heliotrope | heliotrop | heliotropo
carnation: anjer | anjers | carnation | oeillet | clavel | garofano
cyclamen: cyclaam | cyclamen | alpenveilchen
champaca: champaca | champak
ambrette: ambrette | ambrettezaad | muskuszaad | ambrette seed | graine d ambrette | ambrette seeds
lime: limoen | limoenen | lime | limette | citron vert | lima | limetta | italiensk lime | lime gin fizz
yuzu: yuzu
bitter orange: bittere sinaasappel | bitter orange | bigarade | bitterorange | orange amere | naranja amarga | arancia amara | italiensk bitterapelsin | bitterapelsin | bittersinaasappel
blood orange: bloedsinaasappel | tarocco sinaasappel | tarocco | blood orange | blutorange | orange sanguine | naranja sanguina | arancia rossa | italiensk tarocco apelsin | tarocco apelsin
blood mandarin: bloed mandarijn | bloedmandarijn | blood mandarin | mandarine sanguine
clementine: clementine | clementina
lemon verbena: citroenverbena | verbena | lemon verbena | verveine | zitronenverbene | verbena de limon | vervain
lemongrass: citroengras | lemongrass | zitronengras | citronnelle | hierba limon
fig: vijg | vijgen | vijgenblad | fig | fig leaf | feige | figue | higo | fico | fig milk | white fig | fikonblad | vijgeblad
banana: banaan | banana | banane
mango: mango | mangue
lychee: lychee | litchi | lychees | fruitige lychee | lychee bloesem
blackberry: braam | bramen | blackberry | brombeere | mure | mora
strawberry: aardbei | aardbeien | strawberry | erdbeere | fraise | fresa | fragola
apricot: abrikoos | abrikozen | apricot | aprikose | abricot | albaricoque | albicocca
plum: pruim | pruimen | plum | plums | pflaume | prune | ciruela | prugna | juicy plum | plommon | mirabelle
quince: kwee | kweepeer | quince | quitte | membrillo | mela cotogna
rhubarb: rabarber | rhubarb | rhabarber | rhubarbe | ruibarbo | rabarbaro
red berries: rode bessen | rode vruchten | red berries | red fruits | rote beeren | fruits rouges | frutos rojos | frutti rossi | rode bes | caramelised red fruits | wild berries
nectarine: nectarine | nektarine | nectarina
pomegranate: granaatappel | pomegranate | granatapfel | grenade | granada | melograno | granaatappelbloesem | granatapple | granateple
cucumber: komkommer | cucumber | gurke | concombre | pepino | cetriolo
pistachio: pistache | pistachenoot | pistachio | pistazie | pistacho | pistacchio
hazelnut: hazelnoot | hazelnoten | hazelnut | haselnuss | noisette | avellana | nocciola | hasselnot
praline: praline | pralines | pralinee | white praline
marshmallow: marshmallow | spekje | spekjes | guimauve
sugar: suiker | sugar | zucker | azucar | zucchero | brown sugar | extra icing sugar | icing sugar | vanilla sugar | sugar cane | sugarcane
milk: melk | milk | milch | lait | leche | latte
cream: room | slagroom | cream | sahne | creme | crema | panna | romig | romige | creamy | cremig | cremeux | cremoso | kramackord | whipped cream | chantilly cream
licorice: drop | zoethout | licorice | liquorice | lakritz | reglisse | regaliz | liquirizia
rum: rum | rhum | ron | rom | rum jungle | rum pure jungle essence | white rum
cognac: cognac | brandy
whiskey: whisky | whiskey
wine: wijn | wine | wein | vin | vino
champagne: champagne
anise: anijs | anise | anis | anice
star anise: steranijs | star anise | sternanis | badiane | anis estrellado | anice stellato | stjarnanis
coriander: koriander | coriander | coriandre | cilantro | coriandolo | coriander seeds | koriandersamenol | koriandersamen
cumin: komijn | cumin | kreuzkummel | comino
caraway: karwij | karwijzaad | caraway | kummel | carvi | alcaravea
tarragon: dragon | tarragon | estragon | artemisia dracunculus | dragoncello
thyme: tijm | thyme | thymian | thym | tomillo | timo | timjan
bay leaf: laurier | laurierblad | bay leaf | laurel | lorbeer | alloro | bay
clary sage: scharlei | muskaatsalie | clary sage | sauge sclaree | muskatellersalbei | salvia sclarea | muskatellsalvia
davana: davana | davana essential
wormwood: alsem | absint | wormwood | absinthe | wermut | ajenjo | assenzio | artemisia | malurt | mugwort
elemi: elemi
galbanum: galbanum
frankincense: olibanum | frankincense | weihrauchharz | encens oliban
labdanum: labdanum | ladanum | cistus labdanum | cistus | ciste | cistrose | rockrose resin | zistrose labdanum | cistus absolutes | cistus incanus
resin: hars | harsen | resin | resins | harz | resine | resina
ambergris: ambergris | grijze amber | ambre gris | amber gris | ambra grigia | ambar gris | ambergrijs | grey amber
ambroxan: ambroxan | ambrox | ambroxide | ambrofix | ambrofixtm | ambrox super | orcanox | cetalox
cashmeran: cashmeran | kasjmierhout | cashmere wood | bois de cachemire | kaschmirholz | cashmere | cashmeran woods | kasjmiermuskus | kasjmier | cashmerewood | kashmirtra | cashmeran wood | signature cashmeran wood
iso e super: iso e super
hedione: hedione
aldehydes: aldehyden | aldehyde | aldehydes | aldeidi
white musk: witte musk | witte muskus | white musk | weisser moschus | musc blanc | almizcle blanco | muschio bianco | white musks | sylkolide | silkolide | sylkoldie
civet: civet | civette | zibet | zibetone
castoreum: castoreum | bevergeil
birch: berk | berkenhout | berkenteer | birch | birch tar | birke | bouleau | abedul | betulla | berkenblad | birch leaves | bjork
cypress: cipres | cypress | zypresse | cypres | cipresso | nutkacypress
pine: den | dennen | dennennaald | dennennaalden | pine | pine needles | kiefer | pin | pino | stone pine
fir: spar | sparrenhout | vurenhout | zilverspar | fir | balsam fir | tanne | sapin | abeto | abete | silvergran | fir balsam
oak: eik | eikenhout | oak | oakwood | eiche | chene | roble | quercia | oak wood
mahogany: mahonie | mahoniehout | mahogany | mahagoni | acajou | caoba | mogano | mahognytra | mahognytre
rosewood: palissander | rozenhout | rosewood | rosenholz | bois de rose | palisandro | rosentra | brazilian rosewood | braziliaans rozenhout | braziliaanse rozenhout
ebony: ebbenhout | ebbehout | ebony | ebenholz | ebene | ebano
olive tree: olijfboom | olijf | olijfhout | olive | olive tree | olivenbaum | olivier | olivo | olivtra | olijfboom bloesem
papyrus: papyrus | papiro | papyrustra | papyrus wood
moss: mos | moss | moos | mousse | musgo | mossig | mossige | mossy | moosig | mossa | mose
hay: hooi | hay | heu | foin | heno | fieno
grass: gras | grass | herbe | hierba | erba | groen gras | green ras
smoke: rook | rokerig | smoke | rauch | fumee | humo | fumo
salt: zout | zeezout | salt | sea salt | salz | sel | sal | sale | salzige | salta marina noter
mineral: mineraal | minerale | mineralen | mineral | mineralisch | mineraux
ozonic: ozonisch | ozonische | ozon | ozonic | ozone | ozono | ozoniskt ackord | ozoniskt
marine: zee | zeegeur | mariene | sea | sea notes | maritime | meer | marin | marino | marine breeze | sea water | zeewater | salta marina | zeenoten
solar notes: zonnenoten | zonnige noten | zon | solar notes | solar | sonne | solaire | sunny
caviar: kaviaar | caviar | kaviar
monoi: monoi | monoi olie | monoi oil | tiare
spicy: specerijen | specerij | spices | spicy | kruidig | kruidige | kruiden | gewurze | wurzig | epices | epice | especias | especiado | spezie | speziato | especiadas | woody spices
oriental: oriental | orientaal | orientaals | orientaalse | orientalisch | orientale | oosters | oosterse
woody: houtachtig | houtachtige | houtsoorten | houtakkoorden | woody | holzig | boise | boisee | amaderado | amaderada | legnoso | legnosa | hout | wood | woods | blonde woods | torra traslag | tranoter | trenoter | woodsy | modern woods | red woods | white woods | vibrant woods | holzer | muskusachtige hout
aromatic: aromatisch | aromatische | aromatic | aromatique | aromatico | aromatica | aromatische kruiden
floral: bloemig | bloemige | bloemen | bloemblaadjes | floral | florale | blumig | floreale | fleuri | white flowers | transparent white flowers | witte bloemen | vita blommor | weisse bluten | rose bouquet
fruity: fruitig | fruitige | fruity | fruchtig | fruite | frutal | fruttato
sweet: zoet | zoete | sweet | suss | sucre | dulce | dolce
powdery: poederachtig | poederig | powdery | pudrig | poudre | atalcado | cipriato | powdery facets
fresh: fris | frisse | fresh | frisch | frais | fresco | fresca
citrus: citrus | citrusachtig | citrusvruchten | citrus vruchten | zitrus | zitrisch | agrumes | hesperide | citrico | agrumato | candied citrus | citrus absolut | citruses | citric
aquatic: aquatisch | aquatische | aqua | aquatic | aquatique | acuatico | acquatico | marien | waterig | vatten | vatten ackord | water | water notes | water noten | watery | akvatiska noter | aquatic green | raindrop | akvatiska
green: groen | groene | green | grun | vert | verde | gront ackord | gront | gronne toner | grona noter | gron | grona | gronne | green nuances
gourmand: gourmand
chypre: chypre
fougere: fougere | fougeres | fern | varen | farn | fougere accent
musky: muskusachtig | musky | moschusartig | musque | almizclado | muschiato
earthy: aards | aardse | earthy | erdig | terreux | terroso
belambre: belambre | belambra | belambre hout | belambra hout | belambre wood | belambra tree
lavandin: lavandin
peppermint: pepermunt | peppermint | pfefferminze | pfefferminz | menthe poivree | menta piperita | pepparmynta | fersk peppermint
sichuan pepper: sichuan peper | szechuan peper | sichuan pepper | szechuan pepper | sichuanpfeffer | poivre de sichuan | kinesisk peppar
white pepper: witte peper | white pepper | weisser pfeffer | poivre blanc | pimienta blanca | pepe bianco
chili pepper: chilipeper | chili peper | chili | chili pepper | chilischote | piment | rode peper | red pepper | roter pfeffer | poivre rouge | spaanse peper
jasmine sambac: sambac | jasmijn sambac | sambac jasmijn | jasmine sambac | sambac jasmine | jasmin sambac | jasmine sambac absolutes
green apple: groene appel | green apple | gruner apfel | pomme verte | manzana verde | mela verde | granny smith apple | gront apple ackord | gront apple
green mandarin: groene mandarijn | green mandarin | grune mandarine | mandarine verte | mandarina verde
date: dadel | dadels | date | dates | dattel | datteln | datte | datil | dattero
driftwood: drijfhout | driftwood | treibholz | bois flotte
maple wood: esdoornhout | esdoorn | maple wood | maple | ahornholz | bois d erable
seaweed: zeewier | seaweed | algen | algae | algue | algues | alga | alghe
cypriol: cypriol | nagarmotha | nagarmotha hout | papyrus root | nagarmotha wood | cypriol essential | cypriol or nagarmotha
calone: calone
calypsone: calypsone
meringue: meringue | schuimpje | baiser
kulfi: kulfi
cade: cade | cade olie | cade oil
chinotto: chinotto
styrax: styrax | storax | storaxboom
plum blossom: pruimenbloesem | plum blossom | pflaumenblute | fleur de prunier
amberever: amberever | ambrever | amberever neo
berries: bessen | bes | berries | berry | beeren | baies
allspice: pimentbes | pimentbessen | piment bes | pimento bes | permento bes | pimento | allspice | piment de la jamaique | jamaica pepper | nelkenpfeffer | pimento berries
cinnamon liqueur: kaneellikeur | kaneel likeur | cinnamon liqueur | zimtlikor | liqueur de cannelle
akigalawood: akigalawood
blackcurrant bud: zwarte bessenknop | zwarte bessenknoppen | blackcurrant bud | blackcurrant buds | cassis bud | cassis buds | bourgeon de cassis | bourgeons de cassis | zwarte bessenblad | svartvinbarsknoppar
bourbon geranium: bourbon geranium | geranium bourbon | geranie bourbon | geranio bourbon
nylon: nylon
rose oud: roos oud | rozen oud | rose oud | oud rose | rose et oud | rosa oud
leather vanilla: leer vanille | leather vanilla | vanilla leather | cuir vanille
liqueur: likeur | liqueur | liquorous | liquoreux | liquor | likor | licor | liquore
sweet pea: lathyrus | pronkerwt | sweet pea | wicke | pois de senteur | guisante de olor | pisello odoroso
poppy: klaproos | papaver | poppy | scarlet poppy | himalaya papaver | mohn | coquelicot | pavot | amapola | papavero
hibiscus: hibiscus | red hibiscus | hibisco | ibisco
bluebell: wilde hyacint | bluebell | bluebells | jacinthe des bois
beeswax: bijenwas | beeswax | honeycomb | bienenwachs | cire d abeille | cera de abeja | cera d api
barley: gerst | barley | gerste | orge | cebada | orzo
fennel: venkel | fennel | fenchel | fenouil | hinojo | finocchio
persimmon: kaki | persimmon | caqui | sharonfrukt
guava: guave | guava | goyave | guayaba
papaya: papaja | papaya | papaye
mate: mate | yerba mate | paraguay tea
datura: datura | doornappel | woestijn datura
beetroot: rode biet | beetroot | rote bete | betterave | remolacha | barbabietola
butternut: flespompoen | butternut
cactus: cactus | cactusbloem | kaktus
white currant: witte bes | white currant | weisse johannisbeere | groseille blanche
passion flower: passiebloem | passion flower | passionsblume | passiflore | pasiflora | passiflora
opoponax: opoponax | opopanax
chamomile: kamille | chamomile | camomile | camomille | manzanilla | camomilla
hawthorn: meidoorn | hawthorn | may blossom | weissdorn | aubepine | espino blanco | biancospino
mace: foelie | muskaatbloem | mace | macis
coumarin: coumarine | cumarine | coumarin | cumarin | cumarina
tomato leaf: tomatenblad | tomato leaf | tomatenblatt | feuille de tomate | hoja de tomate | foglia di pomodoro
peru balsam: perubalsem | peru balsam | perubalsam | baume du perou | balsamo del peru
angelica: engelwortel | angelica | angelika | angelikawurzel | angelique | angelica root | angelica seeds | kvanne
truffle: truffel | truffle | black truffle | zwarte truffel | trufa | tartufo | tryffel
cotton candy: suikerspin | cotton candy | barbe a papa | zuckerwatte | algodon de azucar | zucchero filato | sockervadd
immortelle: strobloem | immortelle | immortelle absolute | helichrysum | everlasting flower | siempreviva | elicriso
carrot seed: wortelzaad | carrot seed | carrot seeds | carrot | karottensamen | graine de carotte | morotsfro
red currant: rode aalbes | red currant | red currants | rote johannisbeere | groseille | grosella roja | ribes rosso | roda vinbar
dried fruit: gedroogd fruit | dried fruit | dried fruits | trockenfruchte | fruits secs | frutas secas | frutta secca | torkad frukt
ice: ijs | ice | iced | ijsakkoord | eis | icy notes
cotton: katoen | katoenbloesem | cotton | cotton blossom | cotton flower | baumwolle | baumwollblute | fleur de coton | algodon | cotone | bomull
clearwood: clearwood | clearwoodtm
"""
NOTE_CANON = {v.strip(): canon.strip() for line in NOTE_WORDS.strip().splitlines()
              for canon, variants in [line.split(":", 1)] for v in variants.split("|") if v.strip()}
NOTE_EN = set(NOTE_CANON.values())   # the English names, given as "en" on notes the table knows


def plain(s):
    s = re.sub(r"\b[nN]\s*[°º]\s*|\b[nN][oO]\.\s*(?=\d)", "no ", str(s or ""))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def brand_key(brand):
    p = plain(brand)
    if p in BRAND_ALIASES:
        return BRAND_ALIASES[p]
    core = " ".join(w for w in p.split() if w not in BRAND_FILLER) or p
    return BRAND_ALIASES.get(core, core)


def brand_words(key):
    """All words that belong to this house in any spelling (to remove them from product names)."""
    words = set(key.split())
    for alias, k in BRAND_ALIASES.items():
        if k == key:
            words.update(alias.split())
    return words


def name_key(name, bkey, promo=True):
    """The name as a key: no brand words, filler or promotion words (promo=False keeps those, for the keys
    names had before PROMO_TAIL, see build)."""
    drop = brand_words(bkey)
    out = []
    # The colour option at the end ("Paradigme - Neutral" on prada.com) too: otherwise the brand site's page and a
    # shop's page of one perfume never meet (2026-11-27). promo=False keeps it, so the old key still finds the id.
    for w in plain(strip_promo(strip_line(VARIANT_TAIL.sub("", str(name or "")), bkey)) if promo else name).split():
        if w in drop or w in NAME_FILLER:
            continue
        w = "homme" if w in MALE_WORDS else "femme" if w in FEMALE_WORDS else w
        if not out or out[-1] != w:
            out.append(w)
    return " ".join(out)


def known_house(brand):
    k = brand_key(brand)
    return k in BRAND_ALIASES or k in BRAND_ALIASES.values()


def pick_brand(brands, name):
    """The perfume house from a list like Open Beauty Facts' "L'Oréal, Giorgio Armani": the first one that
    occurs in the product name, else the first known house (BRAND_ALIASES), else the first one."""
    brands = [b.strip() for b in brands if b and b.strip()]
    if not brands:
        return ""
    words = f" {plain(name)} "
    for b in brands:
        k = brand_key(b)
        spellings = {plain(b), k} | {a for a, v in BRAND_ALIASES.items() if v == k}
        if any(s and s not in BRAND_FILLER and f" {s} " in words for s in spellings):
            return b
    return next((b for b in brands if known_house(b)), brands[0])


def strip_brand(name, brand):
    """The name without the brand in front ("Hugo Boss RED" -> "RED", "Chanel - Chance Eau Tendre" ->
    "Chance Eau Tendre"), as long as a real name is left; only the brand as written is removed, so
    "Boss Woman" by Hugo Boss stays as it is."""
    bw = plain(brand).split()
    if not bw:
        return name
    tokens = [(m.end(), w) for m in re.finditer(r"\w+", name) for w in plain(m.group()).split()]
    if [w for _, w in tokens[:len(bw)]] != bw:
        return name
    rest = name[tokens[len(bw) - 1][0]:].strip(" -–—:,|/·")
    left = [w for w in plain(rest).split() if w not in NAME_FILLER | MALE_WORDS | FEMALE_WORDS | PRODUCT_WORDS]
    return rest if left else name


# How brand sites dress up a note name (French mostly): connecting words, "essence/huile/fleur/bois de", origins and
# trade names. Only used to find the note inside such a name (note_key), never on their own.
NOTE_DECOR = {"de", "d", "l", "du", "des", "la", "le", "di", "del", "della", "essence", "essences", "huile", "fleur",
              "fleurs", "bois", "absolue", "absolu", "extrait", "coeur", "italiens", "italienne", "italiennes", "italien",
              "calabre", "sicile", "siciliens", "sicilienne", "atlas", "virginie", "haiti", "indonesie", "madagascar",
              "orpur", "naturel", "naturelle", "naturels", "co2"}   # "Pink Pepper CO2": the way it was extracted


NORDIC = str.maketrans({"ø": "o", "Ø": "o", "æ": "a", "Æ": "a"})   # plain() drops them: "grønn" became "grnn"


def note_plain(s):
    """plain() for a note name, but a name in another script (Cyrillic "Бергамот", Greek "Βανίλια", "バニラ") is kept in
    that script instead of becoming "" and being dropped: it stays a note of its own until NOTE_WORDS has it.
    Latin names are cleaned exactly as plain() does."""
    s = str(s or "").translate(NORDIC)
    if not any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in s):
        return plain(s)
    # Accents go in Greek and Cyrillic ("Βανίλια" = "Βανιλια"); in Japanese the marks change the sound (バ is not ハ).
    out, base = [], ""
    for c in unicodedata.normalize("NFKD", s):
        if unicodedata.combining(c) and base.startswith(("GREEK", "CYRILLIC", "LATIN")):
            continue
        if not unicodedata.combining(c):
            base = unicodedata.name(c, "")
        out.append(c)
    s = unicodedata.normalize("NFC", "".join(out)).lower()
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def note_key(note):
    """The note as one key across shops and languages: "Rum Akkoord" = "rum", "Kastanjes" = "chestnut",
    "Tuberoos (Nachthyacint)" = "tuberose", "Indiase Patchouli" = "patchouli". "" for things that aren't a note
    ("Bovenlichaam", a lone "Noot")."""
    p = NOTE_PREFIX.sub("", note_plain(re.sub(r"\([^)]*\)", " ", str(note or ""))))
    if re.match(r"(?:een|de|het|a|an|the|ein|eine|un|une|una)\b", p):   # a piece of a sentence: "Een intrigerende"
        return ""
    key = " ".join(unglue(w) for w in p.split() if w not in NOTE_FILLER)
    key = " ".join(w for w in key.split() if w not in NOTE_FILLER)
    if not key or key in NOTE_JUNK:
        return ""
    if key in NOTE_CANON:            # the whole name first: "violet leaf" and "orange blossom" are notes of their own
        return NOTE_CANON[key]
    core = " ".join(w for w in key.split() if w not in NOTE_DESCRIPTORS)
    if core and core != key:
        key = core
    if key in NOTE_CANON:
        return NOTE_CANON[key]
    # "Ceder Hout", "Vetiver Hout": the material's wood is the note itself.
    if key.endswith(" hout") and key[:-5] in NOTE_CANON:
        return NOTE_CANON[key[:-5]]
    # Brand sites decorate their notes: "essence de sauge sclarée", "bois de cèdre de l'Atlas", "huile de menthe",
    # "mandarine italiens" (versace.com). Only when such decoration is there (so "Crème brûlée" and "Maanstof Hout"
    # stay notes of their own): without it, the known note that's left, else the longest known note inside, the
    # last one when two are as long (the material comes after "bois de", "fleur de", "huile de").
    words = key.split()
    if not set(words) & NOTE_DECOR:
        return key
    plain_words = [w for w in words if w not in NOTE_DECOR]
    if not plain_words:   # "de Virginie" from "bois de cèdre de l'Atlas et de Virginie": only decoration
        return ""
    if " ".join(plain_words) in NOTE_CANON:
        return NOTE_CANON[" ".join(plain_words)]
    for n in range(len(words) - 1, 0, -1):
        hits = [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
        hits = [h for h in hits if h in NOTE_CANON and h not in NOTE_JUNK]
        if hits:
            return NOTE_CANON[hits[-1]]
    return key


# Dutch glues words together: "Kastanjeakkoord", "Vetiveressence", "Muntolie", "Leernoten", "Roosfacetten".
GLUED = ("akkoorden", "akkoord", "ackord", "essences", "essence", "facetten", "noten", "olie")


def unglue(word):
    """A known note with a filler word glued on, without that word ("kastanjeakkoord" → "kastanje")."""
    if word in NOTE_CANON:
        return word
    for end in GLUED:
        stem = word[:-len(end)]
        if word.endswith(end) and len(stem) >= 3 and stem in NOTE_CANON:
            return stem
    return word


# parfumwebshop.nl puts every tier on one line under "Top noten" ("Bergamot, Appel Hart noten: Salie, Geranium
# Basis noten: Vetiver"): the heart and base notes then also come in as top notes. The top list ends at the first
# label; the notes after it come in again under their own tier.
INLINE_TIER = re.compile(r"(?:^|\s)(?:top|kop|hoofd|hart|basis|base|heart|middle|head)\s?(?:noten|notes|noot|note)\s*:", re.I)


def split_known(note):
    """parfumcenter.nl writes some lists without commas: "Koriander Basilicum Grapefruit" is three notes. Only when every
    word belongs to a known note and there are at least three: "strawberry apple" can be one."""
    words = note.split()
    if len(words) < 3 or note_key(note) in NOTE_EN:
        return [note]
    out, i = [], 0
    while i < len(words):
        n = next((n for n in range(min(4, len(words) - i), 0, -1) if note_key(" ".join(words[i:i + n])) in NOTE_EN), 0)
        if not n:
            return [note]
        out.append(" ".join(words[i:i + n]))
        i += n
    return out if len(out) > 2 else [note]


def tier_notes(notes, tier):
    """The notes a shop gave for one tier, cut off where another tier's label starts inside the list."""
    out = []
    # "Ceder- Amberhout" (parfumwebshop.nl) is two notes, "sandel-en cederhout" too.
    for n in [x for n in notes or [] for x in re.split(r"(?<=\w)-\s+|(?<=\w)-en\s+", str(n)) if x.strip()]:
        m = INLINE_TIER.search(str(n))
        if not m:
            out += split_known(str(n))
            continue
        before, after = str(n)[:m.start()].strip(), str(n)[m.end():].strip()
        if before:
            out.append(before)
            break
        label_tier = "top" if re.match(r"\s*(?:top|kop|hoofd|head)", m.group(0), re.I) else \
            "heart" if re.match(r"\s*(?:hart|heart|middle)", m.group(0), re.I) else "base"
        if label_tier != tier:   # "Basisnoten: ceder" as the first top note: the rest isn't this tier
            break
        if after:                # "Hartnoten: peperhout" in the heart list: just the label repeated
            out.append(after)
    return out


# A more precise note and the general one it belongs to. When one shop says "Peper" and another "Roze peper" for the
# same perfume, they mean the same note (see merge_notes). Notes ending in another note ("bitter orange",
# "white musk") count too, without being listed here.
NOTE_PARENTS = {
    "pink pepper": "pepper", "black pepper": "pepper", "glazed chestnut": "chestnut", "bourbon vanilla": "vanilla",
    "blood mandarin": "mandarin", "blood orange": "orange", "bitter orange": "orange", "white musk": "musk",
    "clary sage": "sage", "star anise": "anise", "frankincense": "incense", "ambergris": "amber",
    "blackcurrant": "berries", "cinnamon liqueur": "cinnamon", "sichuan pepper": "pepper", "peppermint": "mint",
    "blackcurrant bud": "blackcurrant", "bourbon geranium": "geranium",
}


def parent_of(key, keys):
    """The general note in `keys` that this note is a more precise form of, or None."""
    p = NOTE_PARENTS.get(key)
    if p in keys:
        return p
    words = key.split()
    for i in range(1, len(words)):
        tail = " ".join(words[i:])
        if tail in keys and tail in NOTE_EN:
            return tail
    return None


# Where a note usually sits, for when shops disagree evenly (one says top, another base): from its main accord.
TOP_ACCORDS = {"citrus", "fresh", "fresh spicy", "aromatic", "fruity", "green", "aquatic"}
BASE_ACCORDS = {"woody", "amber", "vanilla", "musky", "balsamic", "leather", "gourmand", "sweet", "earthy", "smoky",
                "nutty", "powdery"}


# Notes whose main accord points to the wrong tier: oakmoss is "green" but a base note (Tom Ford's site only
# mentions it in the text, and it landed in the top notes of Grey Vetiver and Taormina Orange).
USUAL_TIER = {"oakmoss": "base", "moss": "base", "hay": "base", "lavender": "heart", "clary sage": "heart",
              "plum": "heart", "fig": "heart", "tea": "heart", "iris": "heart", "elemi": "heart"}


def usual_tier(key):
    import accords   # here: accords is only needed for this tie-break
    if key in USUAL_TIER:
        return USUAL_TIER[key]
    m = accords.NOTES.get(key)
    if not m:
        return "heart"
    main = max(m, key=m.get)
    return "top" if main in TOP_ACCORDS else "base" if main in BASE_ACCORDS else "heart"


# A brand's own website: its notes are the official ones. They count as confirmed at once (no second shop needed),
# but only for that brand's perfumes (armani.com confirms Armani, never another house). Besides a pyramid, a brand
# site often only names notes in its story ("the signature chestnut accord with a leathered vanilla"): the extension
# sends those as "mentioned", without a tier.
OFFICIAL_SITES = {
    "armani.com": "Armani", "armanibeauty.com": "Armani", "giorgioarmanibeauty.com": "Armani",
    "dior.fr": "Dior", "dior.com": "Dior", "chanel.fr": "Chanel", "chanel.com": "Chanel", "guerlain.fr": "Guerlain",
    "guerlain.com": "Guerlain", "bulgari.com": "Bvlgari", "prada.com": "Prada", "prada-beauty.com": "Prada",
    "rabanne.com": "Rabanne", "hugoboss.com": "Hugo Boss", "gucci.com": "Gucci", "burberry.com": "Burberry",
    "versace.com": "Versace", "givenchybeauty.com": "Givenchy", "mugler.com": "Mugler",
    "carolinaherrera.com": "Carolina Herrera", "jeanpaulgaultier.com": "Jean Paul Gaultier",
    "dolcegabbana.com": "Dolce&Gabbana", "narcisorodriguez.com": "Narciso Rodriguez", "valentino.com": "Valentino",
    "valentino-beauty.com": "Valentino", "valentino-beauty.co.uk": "Valentino", "valentino-beauty.us": "Valentino",
    "valentino-beauty.fr": "Valentino", "valentino-beauty.de": "Valentino", "valentino-beauty.it": "Valentino", "ysl.com": "Yves Saint Laurent", "yslbeauty.com": "Yves Saint Laurent",
    "lancome.nl": "Lancôme", "lancome.de": "Lancôme", "lancome.fr": "Lancôme", "lancome.co.uk": "Lancôme",
    "zara.com": "Zara", "goldfieldandbanks.com": "Goldfield & Banks", "etatlibredorange.com": "Etat Libre d'Orange",
    "profumum.com": "Profumum Roma",
    "tomford.com": "Tom Ford", "tomfordbeauty.com": "Tom Ford", "acquadiparma.com": "Acqua di Parma", "amouage.com": "Amouage",
    "ateliercologne.com": "Atelier Cologne", "bykilian.com": "Kilian", "kilian.com": "Kilian", "byredo.com": "Byredo",
    "clivechristian.com": "Clive Christian", "creedboutique.com": "Creed", "creedfragrances.co.uk": "Creed",
    "diptyqueparis.com": "Diptyque", "exnihilo-paris.com": "Ex Nihilo", "florislondon.com": "Floris",
    "fredericmalle.com": "Frederic Malle", "hermes.com": "Hermès", "jomalone.co.uk": "Jo Malone London",
    "jomalone.com": "Jo Malone London", "juliettehasagun.com": "Juliette Has A Gun", "kayali.com": "Kayali",
    "lattafa.com": "Lattafa", "louisvuitton.com": "Louis Vuitton", "maisoncrivelli.com": "Maison Crivelli",
    "maisonfranciskurkdjian.com": "Maison Francis Kurkdjian", "marcantoinebarrois.com": "Marc-Antoine Barrois",
    "matiere-premiere.com": "Matière Première", "memoparis.com": "Memo Paris", "minnewyork.com": "MiN New York",
    "nishane.com": "Nishane", "ortoparisi.com": "Orto Parisi", "penhaligons.com": "Penhaligon's",
    "sergelutens.com": "Serge Lutens", "smnovella.com": "Santa Maria Novella", "tizianaterenzi.com": "Tiziana Terenzi",
    "viktor-rolf.com": "Viktor&Rolf", "xerjoff.com": "Xerjoff", "bdkparfums.com": "BDK Parfums",
    "bonparfumeur.com": "Bon Parfumeur", "essentialparfums.com": "Essential Parfums", "initioparfums.com": "Initio",
    "lelabofragrances.com": "Le Labo", "maisonmargiela-fragrances.com": "Maison Margiela", "mancera-parfums.com": "Mancera",
    "montaleparfums.com": "Montale", "parfums-de-marly.com": "Parfums de Marly", "rojaparfums.com": "Roja Parfums",
    "azzaro.com": "Azzaro", "isseymiyakeparfums.com": "Issey Miyake", "montblanc.com": "Montblanc", "chloe.com": "Chloé", "esteelauder.com": "Estée Lauder", "elizabetharden.com": "Elizabeth Arden", "cartier.com": "Cartier", "boucheron.com": "Boucheron", "vancleefarpels.com": "Van Cleef & Arpels", "nasomatto.com": "Nasomatto", "lartisanparfumeur.com": "L'Artisan Parfumeur", "goutalparis.com": "Goutal", "aesop.com": "Aesop", "dsdurga.com": "D.S. & Durga", "imaginaryauthors.com": "Imaginary Authors", "zoologistperfumes.com": "Zoologist", "histoiresdeparfums.com": "Histoires de Parfums", "thedifferentcompany.com": "The Different Company", "ormondejayne.com": "Ormonde Jayne", "pnicolai.com": "Parfums de Nicolaï", "carnerbarcelona.com": "Carner Barcelona", "fueguia.com": "Fueguia 1833", "rasasi.com": "Rasasi", "arabianoud.com": "Arabian Oud", "swissarabian.com": "Swiss Arabian", "rituals.com": "Rituals", "bathandbodyworks.com": "Bath & Body Works", "victoriassecret.com": "Victoria's Secret", "phlur.com": "Phlur", "ellisbrooklyn.com": "Ellis Brooklyn", "vilhelmparfumerie.com": "Vilhelm Parfumerie", "lancome.it": "Lancôme", "lancome.es": "Lancôme", "lancome.be": "Lancôme", "lancome-usa.com": "Lancôme", "yslbeauty.co.uk": "Yves Saint Laurent", "yslbeauty.fr": "Yves Saint Laurent", "yslbeautyus.com": "Yves Saint Laurent", "giorgioarmanibeauty-usa.com": "Armani",
    "yslbeauty.de": "Yves Saint Laurent",
    "yslbeauty.it": "Yves Saint Laurent",
    "yslbeauty.es": "Yves Saint Laurent",
    "yslbeauty.ca": "Yves Saint Laurent",
    "yslbeauty.com.au": "Yves Saint Laurent",
    "yslbeauty.ch": "Yves Saint Laurent",
    "giorgioarmanibeauty.com.au": "Armani",
    "lancome.ca": "Lancôme",
    "lancome.com.au": "Lancôme",
    "lancome.pl": "Lancôme",
    "lancome.se": "Lancôme",
    "mugler.fr": "Mugler",
    "mugler.co.uk": "Mugler",
    "mugler.de": "Mugler",
    "mugler.nl": "Mugler",
    "esteelauder.co.uk": "Estée Lauder",
    "esteelauder.fr": "Estée Lauder",
    "esteelauder.de": "Estée Lauder",
    "esteelauder.nl": "Estée Lauder",
    "esteelauder.com.au": "Estée Lauder",
    "esteelauder.ca": "Estée Lauder",
    "jomalone.fr": "Jo Malone London",
    "jomalone.de": "Jo Malone London",
    "jomalone.nl": "Jo Malone London",
    "jomalone.it": "Jo Malone London",
    "jomalone.es": "Jo Malone London",
    "jomalone.com.au": "Jo Malone London",
    "jomalone.ca": "Jo Malone London",
    "tomfordbeauty.co.uk": "Tom Ford",
    "tomfordbeauty.fr": "Tom Ford",
    "tomfordbeauty.com.au": "Tom Ford",
    "fredericmalle.co.uk": "Frederic Malle",
    "fredericmalle.fr": "Frederic Malle",
    "bykilian.co.uk": "Kilian",
    "bykilian.fr": "Kilian",
    "clinique.com": "Clinique",
    "ninaricci.com": "Nina Ricci",
    "christianlouboutin.com": "Christian Louboutin",
    "kenzoparfums.com": "Kenzo",
    "perfumesloewe.com": "Loewe",
    "loewe.com": "Loewe",
    "celine.com": "Celine",
    "fendi.com": "Fendi",
    "zadig-et-voltaire.com": "Zadig & Voltaire",
    "shiseido.com": "Shiseido",
    "armaf.com": "Armaf",
    "afnan.com": "Afnan",
    "alharamainperfumes.com": "Al Haramain",
    "ajmal.com": "Ajmal",
    "maisonalhambra.com": "Maison Alhambra",
    "joop.com": "Joop!",
    "chopard.com": "Chopard",
    "moschino.com": "Moschino",
    "jimmychoo.com": "Jimmy Choo",
    "ferragamo.com": "Ferragamo",
    "coach.com": "Coach",
    "michaelkors.com": "Michael Kors",
    "arianagrandefragrances.com": "Ariana Grande",
    "soldejaneiro.com": "Sol de Janeiro",
    "glossier.com": "Glossier",
    "mizensir.com": "Mizensir",
    "mdci-parfums.com": "Parfums MDCI",
    "escentric.com": "Escentric Molecules",
    "commodityfragrances.com": "Commodity",
    "henryrose.com": "Henry Rose",
    "boysmells.com": "Boy Smells",
    "dossier.co": "Dossier",
    "alexandriafragrances.com": "Alexandria Fragrances",
    "lalique.com": "Lalique",
    "rochas.com": "Rochas",
    "loccitane.com": "L'Occitane",
    "eliesaab.com": "Elie Saab",
    "abercrombie.com": "Abercrombie & Fitch",
    "cleanbeauty.com": "Clean",
    "maisonlouismarie.com": "Maison Louis Marie",
    "nestnewyork.com": "Nest New York",
    "joloves.com": "Jo Loves",
    "moltonbrown.com": "Molton Brown",
    "moltonbrown.co.uk": "Molton Brown",
    "bondno9.com": "Bond No. 9",
    "boadiceaperfumes.com": "Boadicea the Victorious",
    "electimuss.com": "Electimuss",
    "arquiste.com": "Arquiste",
    "atelierdesors.com": "Atelier des Ors",
    "masquemilano.com": "Masque Milano",
    "tauerperfumes.com": "Tauer Perfumes",
    "ralphlauren.com": "Ralph Lauren",
    "calvinklein.com": "Calvin Klein",
    "zinodavidoff.com": "Davidoff",
    "lacoste.com": "Lacoste",
    "diesel.com": "Diesel",
    "diptyqueparis.fr": "Diptyque",
    "lattafaperfumes.com": "Lattafa",
    "lattafa-usa.com": "Lattafa",
    "maisonmargiela.com": "Maison Margiela",
    "victoriassecret.co.uk": "Victoria's Secret",
    "creedfragrance.com": "Creed",
}


# Note words that are also everyday words in a brand's story ("the" = French thé, "room" = Dutch cream): not taken
# from "mentioned" (the same list as PROSE_NOISE in content.js).
PROSE_NOISE = {"the", "te", "tee", "den", "pin", "room", "drop", "peer", "rook", "sale", "sal", "sel", "vin", "zee", "zon",
               "sea", "meer", "lis", "lys", "heu", "eik", "mos", "hars", "gras", "erba", "fico", "foin", "humo", "fumo", "lima",
               "mora", "pera", "mela", "kers", "spar", "loto", "creme", "cream", "solar", "sonne", "marin", "resin",
               "date", "apple", "coco"}   # "date" from delivery dates, "apple" from Apple Pay (versace.com, chanel.com),
               # "coco" from Coco Chanel (Swedish and Portuguese "coco" is coconut)


def is_official(shop, brand):
    """True when this shop is the brand's own website."""
    house = OFFICIAL_SITES.get(shop)
    return bool(house) and brand_key(house) == brand_key(brand)


def merge_notes(rows):
    """The notes of one perfume from its fact rows: {tier: [note, …]}. Each note once, however the shops write it:
    - a general note merges into the one more precise form of it ("Peper" + "Roze peper" = pink pepper, confirmed
      by both shops); with two precise forms (pink and black pepper) the general one stays;
    - a note goes in the tier most shops give; an even split goes to where it usually sits; it also shows in another
      tier that the brand's site or CONFIRM_SHOPS shops give (a note in two layers is a fact once it's backed up);
    - it is confirmed once CONFIRM_SHOPS different shops name it, in whichever tier, or at once when the brand's own
      website names it (OFFICIAL_SITES); the official tier then wins, and a note the brand only mentions in its
      text (no tier) goes where the shops put it, or else where it usually sits;
    - a shop's list without a layer ("listed") counts as that shop naming the note, for any shop, and is placed
      the same way as the brand's text notes."""
    official = {r["shop"] for r in rows if is_official(r["shop"], r.get("brand") or "")}
    entries = [(r["shop"], tier, note_key(n), n) for r in rows for tier in ("top", "heart", "base")
               for n in tier_notes(r["notes"].get(tier, []), tier)]
    entries += [(r["shop"], None, note_key(n), n) for r in rows if r["shop"] in official
                for n in r["notes"].get("mentioned", []) if plain(n) not in PROSE_NOISE]
    # A labelled list without a layer (skins.nl "Geurnoten"), from any shop: it names the notes, it doesn't place them.
    entries += [(r["shop"], None, note_key(n), n) for r in rows for n in r["notes"].get("listed", [])]
    entries = [x for x in entries if x[2]]
    keys = {k for _, _, k, _ in entries}
    children = defaultdict(set)
    for k in keys:
        p = parent_of(k, keys)
        if p:
            children[p].add(k)
    into = {p: next(iter(c)) for p, c in children.items() if len(c) == 1}
    shops, spellings, tiers = defaultdict(set), defaultdict(Counter), defaultdict(set)
    for shop, tier, k, name in entries:
        final = into.get(k, k)
        shops[final].add(shop)
        if tier:
            tiers[final].add((shop, tier))
        # The precise note keeps its own spelling; a shop's spelling before a word from a brand's story.
        spellings[final][name] += (1 if final == k else 0) + (1 if tier else 0)
    out = {"top": [], "heart": [], "base": []}
    for k, s in shops.items():
        own = {t for sh, t in tiers[k] if sh in official}
        votes = Counter(t for _, t in tiers[k])   # per layer: how many shops put the note there
        if own:                                   # the brand's own pyramid decides, every layer it gives
            layers = [t for t in ("top", "heart", "base") if t in own]
        elif not votes:                           # only mentioned by the brand: where it usually sits
            layers = [usual_tier(k)]
        else:
            best = max(votes.values())
            tied = [t for t in ("top", "heart", "base") if votes[t] == best]
            main = tied[0] if len(tied) == 1 else (usual_tier(k) if usual_tier(k) in tied else
                                                   "heart" if "heart" in tied else tied[0])
            # A note in a second layer is a fact once it's backed up like a note itself: by CONFIRM_SHOPS shops
            # (Burberry Goddess: vanilla in heart and base). One shop's extra layer, or shops that disagree, give one.
            layers = [t for t in ("top", "heart", "base") if t == main or votes[t] >= CONFIRM_SHOPS]
        name = max(spellings[k].items(), key=lambda kv: (kv[1], -len(kv[0])))[0]
        by_brand = bool(s & official)
        x = {"name": name, "key": k, "shops": len(s), "confirmed": len(s) >= CONFIRM_SHOPS or by_brand}
        if by_brand:
            x["official"] = sorted(s & official)[0]   # the brand's site, shown on the page
        if not x["confirmed"]:
            x["from"] = sorted(s)   # which shop named it, so a page can say where an unconfirmed note comes from
        if k in NOTE_EN:
            x["en"] = k
        for tier in layers:
            out[tier].append(dict(x))
    for tier in out:
        out[tier].sort(key=lambda x: (-x["shops"], x["name"].lower()))
    return out


# Gender words that shops add behind the name ("Stronger With You Mannen", "… voor Vrouwen"); unlike
# "Pour Homme" or "for Her" they are never part of the perfume's own name, so the displayed name drops them.
SHOP_GENDER_TAIL = re.compile(r"(?:\s+(?:voor|fur|für))?\s+(?:mannen|vrouwen|heren|dames|herren|damen)\s*$", re.I)


# Leftovers of a shop's product title that aren't part of the perfume's name: a colour option at the end
# (prada.com: "Olfactories - Compulsion - Neutral"), empty brackets where a size or colour was left out
# ("Luna Rossa Carbon - ( )"), and loose dashes between or around the words.
VARIANT_TAIL = re.compile(r"\s*[-–—|]\s*(neutral|transparent|colou?rless|no colou?r|default)\s*$", re.I)
EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")


def tidy_name(s):
    s = EMPTY_BRACKETS.sub(" ", s)
    s = VARIANT_TAIL.sub("", s)
    s = re.sub(r"(?<=\w)\s+[-–—]\s+(?=\w)", " ", s)     # "Olfactories - Compulsion" -> "Olfactories Compulsion"
    s = " ".join(s.split()).strip(" -–—:,|/·")
    return s


def display_name(name, bkey=""):
    """The name as shown: without shop gender tails ("… Mannen"), promotion words ("- Summer Deal") and the
    house's words in front ("Emporio", "Giorgio", "EA" for Armani), as long as a real name is left."""
    rest = strip_promo(strip_line(SHOP_GENDER_TAIL.sub("", name).strip(), bkey))
    rest = tidy_name(rest)
    orphans = ORPHAN_PREFIX.get(bkey)
    if orphans:
        tokens = list(re.finditer(r"[^\W_]+", rest))
        n = 0
        while n < len(tokens) and plain(tokens[n].group()) in orphans:
            n += 1
        # Only a loose sub-brand word: "Emporio Armani Stronger With You" and "Armani Code" stay as they are.
        if n and n < len(tokens) and plain(tokens[n].group()) not in brand_words(bkey):
            tail = rest[tokens[n].start():].strip(" -–—:,|/·")
            real = [w for w in plain(tail).split() if w not in NAME_FILLER | MALE_WORDS | FEMALE_WORDS | PRODUCT_WORDS]
            if real:
                rest = tail
    # The house behind the name ("Gentlemen Only Givenchy"); "Miss Dior", "Bleu de Chanel" and "Terre d'Hermès" keep it.
    tokens = list(re.finditer(r"[^\W_]+", rest))
    words = [plain(t.group()) for t in tokens]
    for house in {bkey} | {a for a, k in BRAND_ALIASES.items() if k == bkey}:
        n = len(words) - len(house.split())
        if house and n >= 2 and words[n:] == house.split() and words[n - 1] not in DANGLING | {"d", "l"}:
            rest = rest[:tokens[n].start()].strip(" -–—:,|/·")
            break
    return rest if re.search(r"\w", rest) else name


# Words a name can't end with: the house's name came after them and a shop (or the extension) took it out as if it were
# the brand in front ("BLEU DE CHANEL" -> "BLEU DE").
DANGLING = {"de", "du", "des", "di", "del", "della", "von", "of", "pour", "by"}


def restore_brand(name, brand):
    """"BLEU DE" by Chanel -> "BLEU DE CHANEL": the house's name back after a word a name can't end with."""
    w = plain(name).split()
    if not w or w[-1] not in DANGLING or not str(brand or "").strip():
        return name
    return f"{name} {brand.upper() if shouting(name) else brand}"


# Written small inside a name, as brands do in running text ("Oud for Greatness", "Bleu de Chanel").
SMALL_WORDS = {"de", "du", "des", "la", "le", "les", "di", "del", "della", "von", "van", "of", "the", "and", "et", "pour",
               "for", "a", "à", "au", "aux", "en", "in", "on", "with", "y"}


def smart_case(s):
    """A name in capitals written as brands write it in running text: "N°5 L'ÉCRIN D'HIVER" -> "N°5 L'Écrin d'Hiver",
    "OUD FOR GREATNESS" -> "Oud for Greatness". Words with digits (N°5, 1957), without a vowel (XJ, CK) and Roman
    numerals stay as they are. Only for names no shop writes normally."""
    def word(w, first):
        if re.search(r"\d", w) or not re.search(r"[aeiouyàâäéèêëîïôöùûüœ]", w, re.I) or re.fullmatch(r"[IVX]{1,4}", w):
            return w
        if not first and w.lower() in SMALL_WORDS:
            return w.lower()
        m = re.match(r"([DdLl])(['’])(.+)", w)   # d'Hiver, L'Écrin
        if m:
            head = m.group(1).lower() if m.group(1) in "Dd" and not first else m.group(1).upper()
            return head + m.group(2) + word(m.group(3), True)
        return "-".join(p[:1].upper() + p[1:].lower() for p in w.split("-"))
    return " ".join(word(w, i == 0) for i, w in enumerate(str(s).split()))


def shouting(s):
    """ALL CAPS ("STRONGER WITH YOU", "ARMANI"): only used when no shop writes it normally."""
    letters = [c for c in s if c.isalpha()]
    return len(letters) > 3 and all(c.isupper() for c in letters)


class Groups:
    """Union-find over fact rows."""

    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def init(con):
    obf.init(con)
    con.execute("""CREATE TABLE IF NOT EXISTS catalog (
        id TEXT PRIMARY KEY, brand TEXT NOT NULL, name TEXT NOT NULL, conc TEXT NOT NULL, gender TEXT,
        search TEXT NOT NULL, shops INTEGER NOT NULL, reports INTEGER NOT NULL, confirmed INTEGER NOT NULL,
        review TEXT NOT NULL, data TEXT NOT NULL, updated INTEGER NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS catalog_shops ON catalog (shops DESC)")
    # Every key a perfume was ever known by, so its id stays the same when shops' spelling shifts.
    con.execute("CREATE TABLE IF NOT EXISTS catalog_keys (key TEXT PRIMARY KEY, id TEXT NOT NULL)")
    # Barcode -> perfume, for /catalog/lookup (rebuilt with the catalog).
    con.execute("CREATE TABLE IF NOT EXISTS catalog_gtins (gtin TEXT PRIMARY KEY, id TEXT NOT NULL)")
    # Ids that merged into another perfume (old -> new): links, favourites and search engines that still use the
    # old id are sent on (see moved_to).
    con.execute("CREATE TABLE IF NOT EXISTS catalog_moved (old TEXT PRIMARY KEY, new TEXT NOT NULL, day TEXT NOT NULL)")


def gender_tail(nk):
    """("stronger with you homme") -> ("stronger with you", "m"): a gender word at the end of a name key is
    the gender, not part of the name (see build). A name that is only that word keeps it."""
    words = nk.split()
    if len(words) > 1 and words[-1] in ("homme", "femme"):
        return " ".join(words[:-1]), "m" if words[-1] == "homme" else "f"
    return nk, ""


def perfume_id(key):
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def counted(values_by_shop):
    """{value_key: {"name": most common spelling, "shops": n}} from (shop, key, spelling) triples."""
    shops, spellings = defaultdict(set), defaultdict(Counter)
    for shop, key, spelling in values_by_shop:
        if key:
            shops[key].add(shop)
            spellings[key][spelling] += 1
    return {k: {"name": spellings[k].most_common(1)[0][0], "key": k, "shops": len(s), "confirmed": len(s) >= CONFIRM_SHOPS}
            for k, s in shops.items()}


def brand_spellings(rows):
    """One displayed spelling per house, over the whole catalog: the most used one ("Armani" rather than
    "Armani Beauty" or "ARMANI"), written normally when any source does ("Hugo Boss", not "hugo boss")."""
    by_key = defaultdict(Counter)
    for d in rows:
        by_key[d["_bk"]][d["brand"].strip()] += 1
    out = {}
    canon = {brand_key(h): h for h in OFFICIAL_SITES.values()}   # the houses with their own website: their own name
    for bk, spellings in by_key.items():
        if bk in canon:                  # "Tom Ford", not the brand site's "TOM FORD BEAUTY" or a shop's "TOM FORD"
            out[bk] = canon[bk]
            continue
        groups = defaultdict(Counter)
        for s, n in spellings.items():
            groups[s.casefold()][s] = n
        best = max(groups.values(), key=lambda g: sum(g.values()))
        out[bk] = max(best, key=lambda s: (not shouting(s), s != s.lower(), best[s]))
    return out


def search_text(brand, name, rows):
    """What /catalog/search looks in: the shown brand and name plus every spelling a source used and the house's
    short names, so "giorgio armani" still finds a perfume shown under "Armani" and "ysl" Yves Saint Laurent."""
    words = []
    for s in [brand, name, " ".join(sorted(brand_words(brand_key(brand))))] + sorted({r["brand"] for r in rows}) + sorted({r["name"] for r in rows}):
        for w in plain(s).split():
            if w not in words:
                words.append(w)
    return " " + " ".join(words)[:1000] + " "


def combine(rows, ids=None, brands=None):
    """One perfume from its fact rows."""
    keys = Counter(r["_key"] for r in rows)
    key = keys.most_common(1)[0][0]
    pid = ids.pop(0) if ids else perfume_id(key)
    shops = {r["shop"] for r in rows}
    brand = Counter(r["brand"] for r in rows).most_common(1)[0][0]
    brand = (brands or {}).get(rows[0].get("_bk"), brand)
    # The shortest common spelling of the name is usually the clean one ("Stronger With You Absolutely"
    # rather than "Emporio Armani Stronger With You Absolutely"), but not one in ALL CAPS when a shop writes
    # it normally, and without the gender words shops add ("… Mannen").
    # Shops write the retail name ("Boss Bottled"); Open Beauty Facts often has the brand glued on, which
    # strip_brand removes too eagerly ("Hugo Boss Bottled" -> "Bottled"). So shop spellings win when there are any.
    named = [r for r in rows if r["shop"] != obf.SOURCE] or rows
    names = Counter(n for _, n in {(r["shop"], restore_brand(display_name(r["name"], r.get("_bk", "")), brand)) for r in named})   # one vote per shop
    top = names.most_common(1)[0][1]
    # The spelling most shops use (each shop counts once); on a tie the one not in capitals, then the shortest ("Boss Bottled" from two
    # shops beats "Bottled" and "BOTTLED" from one each).
    tied = [n for n, c in names.items() if c == top]
    name = min(tied, key=lambda n: (shouting(n), len(n)))
    # One word that another shop writes with the house's name after it is that full name: "Miss" (dior.com) is
    # "Miss Dior" (Douglas). Only after it: "Dior Sauvage" still loses to "Sauvage".
    if len(plain(name).split()) == 1:
        bw = brand_words(rows[0].get("_bk", ""))
        for n in tied:
            w = plain(n).split()
            if len(w) > 1 and w[0] == plain(name) and bw and all(x in bw for x in w[1:]):
                name = n
                break
    conc = Counter(r.get("_conc", r["conc"]) for r in rows).most_common(1)[0][0]

    gender = counted((r["shop"], r["gender"], r["gender"]) for r in rows if r["gender"])
    notes = merge_notes(rows)
    families = sorted(counted((r["shop"], note_key(f), f) for r in rows for f in r["families"]).values(),
                      key=lambda x: (-x["shops"], x["name"].lower()))
    sizes = Counter()
    for r in rows:
        for ml in set(r["sizes"]):
            sizes[ml] += 1
    gtins = sorted({g for r in rows for g in r["gtins"]})
    frag = Counter(r["perfume_id"] for r in rows if r["perfume_id"])

    review = []
    if len(frag) > 1:
        review.append("several Fragrantica matches")
    if len(gender) > 1 and not any(g["confirmed"] for g in gender.values()):
        review.append("men/women differs between shops")
    # Two shops that both list notes but share none of them: one of them is probably wrong.
    by_shop = defaultdict(set)
    for r in rows:
        for tier in ("top", "heart", "base"):
            by_shop[r["shop"]].update(note_key(n) for n in tier_notes(r["notes"].get(tier, []), tier))
    listed = [s for s in by_shop.values() if s]
    if len(listed) > 1 and not set.intersection(*listed):
        review.append("shops list different notes")

    g = max(gender.values(), key=lambda x: x["shops"])["name"] if gender else None
    name = SHOWN_AS.get((rows[0].get("_bk"), name_key(name, rows[0].get("_bk", "")), g), name)
    confirmed = len({n["key"] for t in notes.values() for n in t if n["confirmed"]})   # a note in two layers is one note
    return {
        "id": pid, "keys": sorted(keys), "brand": brand, "search": search_text(brand, name, rows), "name": name, "conc": conc, "gender": g,
        "shops": len(shops), "reports": len(rows), "confirmedNotes": confirmed, "review": review,
        "data": {
            "notes": notes, "families": families, "genderVotes": sorted(gender.values(), key=lambda x: -x["shops"]),
            "sizes": [ml for ml, _ in sorted(sizes.items())], "gtins": gtins,
            "fragrantica": [int(i) for i, _ in frag.most_common()],
            "fragranticaCounts": [n for _, n in frag.most_common()],   # reports per number (panel_api.fragrantica_owners)
            "shopList": sorted(shops), "langs": sorted({r["lang"] for r in rows if r["lang"]}),
            "firstSeen": min(r["day"] for r in rows), "lastSeen": max(r["day"] for r in rows),
            # The release year shops state (extension 2.0 reads it), only when they all agree.
            "year": (lambda ys: ys.pop() if len(ys) == 1 else None)({r["year"] for r in rows if r.get("year")}),
        },
    }


CHROME_MIN_PERFUMES = 8     # a site needs this many perfumes before a repeated word can count as its menu
CHROME_SHARE = 0.4          # … and the word on at least this share of them
CHROME_SUPPORT = 0.25       # … unless other shops name the note for at least this share of the perfumes they describe


def site_chrome(clusters):
    """{(shop, note key)} that a brand's site "mentions" (notes from its text, no tier) on many of its perfumes
    while other shops rarely name that note for them: words from the site's menu, a "Layer with Grapefruit" tip or
    a payment button, read as notes by older extension versions (2026-12-04: "Apple" on 27 Chanel perfumes from
    Apple Pay, Jo Malone's menu "Peony & Blush Suede" and "English Oak & Hazelnut", Initio's "Musk Therapy").
    A house that really uses a note often keeps it when the other shops name it too, and when no other shop has
    described those perfumes yet there is nothing to go on, so it stays (Initio's own note lists: musk, vanilla).
    A note in the perfume's own name always stays ("English Oak & Hazelnut"; see build).
    clusters: [[fact row, …] per perfume]."""
    seen, total = defaultdict(set), defaultdict(set)
    for i, rows in enumerate(clusters):
        for r in rows:
            m = r["notes"].get("mentioned") if isinstance(r["notes"], dict) else None
            if m is None:
                continue
            total[r["shop"]].add(i)
            for n in m:
                k = note_key(n)
                if k:
                    seen[(r["shop"], k)].add(i)
    out = set()
    for (shop, k), ids in seen.items():
        n = len(total[shop])
        if n < CHROME_MIN_PERFUMES or len(ids) / n < CHROME_SHARE:
            continue
        compared = support = 0
        for i in ids:
            other = [note_key(x) for r in clusters[i] if r["shop"] != shop and isinstance(r["notes"], dict)
                     for t in ("top", "heart", "base") for x in r["notes"].get(t, [])]
            if other:
                compared += 1
                support += k in other
        if compared and support / compared < CHROME_SUPPORT:   # nothing to compare with: kept (Initio's own lists)
            out.add((shop, k))
    return out


def build(con):
    """Rebuild the catalog table from all facts. Returns the number of perfumes."""
    con.row_factory = sqlite3.Row
    rows, sources = [], []
    for r in con.execute("SELECT * FROM facts"):
        d = dict(r)
        for k in ("sizes", "gtins", "notes", "families"):
            d[k] = json.loads(d[k] or "[]")
        sources.append(d)
    # Perfumes from Open Beauty Facts (see obf.py) count as one more source, like a shop.
    sources += obf.as_facts(con)
    # Deodorants, shower gels, body mists … of a perfume line are not the perfume (shops and older extension
    # versions sometimes sent them): left out, so "Boss Bottled Deodorant" never becomes a perfume of its own.
    sources = [d for d in sources if not obf.not_perfume(d["brand"], d["name"])]
    for d in sources:
        bk = brand_key(d["brand"])
        raw = name_key(d["name"], bk)   # the key before fact_name, so ids stay the same (see _oldkeys)
        d["name"] = fact_name(d["name"], d["conc"])
        nk = name_key(d["name"], bk)
        if not nk:
            continue
        d["_rawname"] = gender_tail(raw)[0]
        # A gender word at the end ("Stronger With You Mannen", "Guilty Pour Homme") says who the perfume is
        # for, so it becomes the gender instead of part of the name. Men's and women's versions still stay
        # apart through the gender. A name that is only that word ("Dior Homme") keeps it.
        d["_oldname"] = nk   # the key before this rule, so ids stay the same (see below)
        d["_promoname"] = name_key(d["name"], bk, promo=False)   # and before PROMO_TAIL
        d["_rawg"] = d["gender"] if d["gender"] in ("m", "f") else ""
        nk, implied = gender_tail(nk)
        if implied and d["gender"] not in ("m", "f", "u"):
            d["gender"] = implied
        d["_name"] = f"{bk}|{nk}"
        d["_bk"] = bk
        rows.append(d)

    # A fact without a concentration joins the single concentration that perfume has; with two or more
    # (Sauvage edt and parfum) it stays on its own.
    concs = defaultdict(set)
    for d in rows:
        if d["conc"]:
            concs[d["_name"]].add(d["conc"])
    for d in rows:
        c = concs[d["_name"]]
        d["_conc"] = d["conc"] or (next(iter(c)) if len(c) == 1 else "")
        d["_base"] = f"{d['_name']}|{d['_conc']}"

    # Men's/women's versions with the same name stay apart; facts without it join the single one there is.
    genders = defaultdict(set)
    for d in rows:
        if d["gender"] in ("m", "f"):
            genders[d["_base"]].add(d["gender"])
    note_keys = {id(d): {note_key(n) for t in ("top", "heart", "base") for n in tier_notes(d["notes"].get(t, []), t)}
                 if isinstance(d["notes"], dict) else set() for d in rows}
    by_gender = defaultdict(lambda: {"m": set(), "f": set()})
    for d in rows:
        if d["gender"] in ("m", "f"):
            by_gender[d["_base"]][d["gender"]] |= note_keys[id(d)]
    for d in rows:
        g = d["gender"] if d["gender"] in ("m", "f") else (next(iter(genders[d["_base"]])) if len(genders[d["_base"]]) == 1 else "")
        if not g and len(genders[d["_base"]]) == 2:   # both exist (Versace Eros): the one whose notes it shares
            m, f = (len(note_keys[id(d)] & by_gender[d["_base"]][x]) for x in "mf")
            g = "m" if m >= 3 and m > 2 * f else "f" if f >= 3 and f > 2 * m else ""
        d["_key"] = d["_base"] + "|" + g
        # Keys this row may have had before: the name with the gender word, and the gender as the shop
        # sent it (before it was filled in from the name or from the only men's/women's version). Last the
        # concentration as the shop sent it: before another shop filled it in, the key had none.
        d["_oldkeys"] = [f"{d['_bk']}|{n}|{c}|{x}" for c in dict.fromkeys((d["_conc"], d["conc"]))
                         for n in dict.fromkeys((d["_name"].split("|", 1)[1], d["_oldname"], d["_promoname"], d["_rawname"]))
                         for x in dict.fromkeys((g, d["_rawg"], ""))]

    groups = Groups(len(rows))
    first_by = {}
    for i, d in enumerate(rows):
        for link in [("k", d["_key"])] + [("g", g) for g in d["gtins"]]:
            if link in first_by:
                groups.join(first_by[link], i)
            else:
                first_by[link] = i
    clusters = defaultdict(list)
    for i, d in enumerate(rows):
        clusters[groups.find(i)].append(d)
    # A word a brand's site "mentions" on most of its pages is its menu or a tip, not a note (site_chrome).
    noise = site_chrome(list(clusters.values()))
    if noise:
        for d in rows:
            m = d["notes"].get("mentioned") if isinstance(d["notes"], dict) else None
            if m:
                own = f" {plain(d["name"])} "
                d["notes"] = {**d["notes"], "mentioned": [n for n in m if (d["shop"], note_key(n)) not in noise
                                                        or f" {plain(n)} " in own or f" {note_key(n)} " in own]}

    # Stable ids: a perfume keeps the id one of its keys had before. When an old perfume is split, the part
    # with most reports keeps the id and the others get a new one; when two merge, the id most of its rows had wins.
    brands = brand_spellings(rows)
    known = dict(con.execute("SELECT key, id FROM catalog_keys").fetchall())
    # On a tie the id with the most confirmed notes wins: that one may have a published page (Prada Paradigme from
    # douglas.nl and prada.com, 2026-11-27, kept the shop's unpublished id at first).
    before = dict(con.execute("SELECT id, confirmed FROM catalog").fetchall())
    taken, out, merged = set(), [], []
    order = sorted(clusters.values(), key=len, reverse=True)
    firsts = [Counter(next(known[k] for k in r["_oldkeys"] if k in known) for r in c
                      if any(k in known for k in r["_oldkeys"])) for c in order]
    claimed = Counter(i for f in firsts for i in f)
    page = lambda i: before.get(i, 0) >= PAGE_CONFIRMED
    for c, old in zip(order, firsts):
        # Also every other id a row's older keys point to (prada.com's "Paradigme - Neutral" had its own), so a
        # published one can win even when most rows' first key already points to the shop's id. Never an id another
        # perfume still has as its own (a key without gender can point to the men's version of a name).
        also = {known[k] for r in c for k in r["_oldkeys"] if k in known} - set(old)
        also = {i for i in also if not claimed[i]}
        ids = [i for i in sorted(list(old) + sorted(also), key=lambda i: (not page(i), -old.get(i, 0), -before.get(i, 0), i))
               if i not in taken]
        old = old + Counter()   # a copy; the merged ids below include the extra ones
        old.update({i: 0 for i in also})
        p = combine(c, ids[:1], brands)
        while p["id"] in taken:   # a new id that happens to be in use already
            p["id"] = perfume_id(p["id"] + "+")
        taken.add(p["id"])
        out.append(p)
        merged += [(i, p["id"]) for i in old if i != p["id"] and i in before]
    now = int(time.time())
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    with con:
        con.executemany("INSERT OR REPLACE INTO catalog_moved (old, new, day) VALUES (?, ?, ?)",
                        [(o, n, day) for o, n in merged if o not in taken])
        # An id that exists again (split back) is no longer moved; a chain old -> mid -> new points straight on.
        con.executemany("DELETE FROM catalog_moved WHERE old=?", [(i,) for i in taken])
        con.execute("UPDATE catalog_moved SET new = (SELECT m.new FROM catalog_moved m WHERE m.old = catalog_moved.new) "
                    "WHERE new IN (SELECT old FROM catalog_moved)")
        con.executemany("INSERT OR REPLACE INTO catalog_keys (key, id) VALUES (?, ?)",
                        [(k, p["id"]) for p in out for k in p["keys"]])
        con.execute("DELETE FROM catalog")
        con.execute("DELETE FROM catalog_gtins")
        con.executemany("INSERT OR IGNORE INTO catalog_gtins (gtin, id) VALUES (?, ?)",
                        [(g, p["id"]) for p in out for g in p["data"]["gtins"]])
        con.executemany("""INSERT OR REPLACE INTO catalog (id, brand, name, conc, gender, search, shops, reports,
                confirmed, review, data, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        [(p["id"], p["brand"], p["name"], p["conc"], p["gender"],
                          p["search"], p["shops"], p["reports"],
                          p["confirmedNotes"], json.dumps(p["review"]), json.dumps(p["data"], ensure_ascii=False), now)
                         for p in out])
    return len(out)


def row_out(r, full=False):
    p = {"id": r["id"], "brand": r["brand"], "name": r["name"], "conc": r["conc"] or None, "gender": r["gender"],
         "shops": r["shops"], "confirmedNotes": r["confirmed"]}
    if full:
        data = json.loads(r["data"])
        p.update({"reports": r["reports"], "review": json.loads(r["review"]), **data, "license": "ODbL-1.0"})
        if obf.SOURCE in data.get("shopList", []):
            p["attribution"] = obf.ATTRIBUTION
    return p


def search(con, q):
    words = plain(q).split()[:6]
    if not words:
        return []
    con.row_factory = sqlite3.Row
    where = " AND ".join("search LIKE ?" for _ in words)
    rows = con.execute(f"SELECT * FROM catalog WHERE {where} ORDER BY shops DESC, reports DESC LIMIT 20",
                       [f"% {w}%" for w in words])
    return [row_out(r) for r in rows]


def moved_to(con, pid):
    """The id a perfume merged into, or None."""
    try:
        r = con.execute("SELECT new FROM catalog_moved WHERE old=?", (pid,)).fetchone()
    except sqlite3.OperationalError:   # a database from before catalog_moved
        return None
    return r[0] if r else None


def perfume(con, pid):
    """The full perfume, also for an old id that merged into another one (then with "movedFrom")."""
    con.row_factory = sqlite3.Row
    r = con.execute("SELECT * FROM catalog WHERE id=?", (pid,)).fetchone()
    if not r and (new := moved_to(con, pid)):
        r = con.execute("SELECT * FROM catalog WHERE id=?", (new,)).fetchone()
        return {**row_out(r, full=True), "movedFrom": pid} if r else None
    return row_out(r, full=True) if r else None


GTIN_RE = re.compile(r"^\d{8,14}$")


def lookup(con, gtins=(), brand="", name="", conc="", gender=""):
    """The perfume a shop page shows, for the extension's "own database first" (GET /catalog/lookup):
    first by barcode, then by brand + name + concentration (+ men/women) the same way build() matches.
    Only exact matches; no guessing. Returns the full perfume or None."""
    con.row_factory = sqlite3.Row
    for g in gtins:
        g = str(g).strip()
        if GTIN_RE.match(g):
            r = con.execute("SELECT id FROM catalog_gtins WHERE gtin=?", (g.zfill(13)[-13:] if len(g) <= 13 else g,)).fetchone()
            if r and (p := perfume(con, r["id"])):
                return p
    bk = brand_key(brand)
    nk, implied = gender_tail(name_key(name, bk))
    if not bk or not nk:
        return None
    g = gender if gender in ("m", "f") else implied
    # Every key this brand + name was ever known by (keys are "brand|name|conc|gender"; plain() keeps them free
    # of LIKE wildcards). A concentration or gender the page gives must fit; what it doesn't give may be anything,
    # but then it has to point at one perfume only (Guilty for men and for women: no match).
    known = [(k.split("|")[2], k.split("|")[3], i) for k, i in
             con.execute("SELECT key, id FROM catalog_keys WHERE key LIKE ?", (f"{bk}|{nk}|%",)) if k.count("|") == 3]
    known = [(c, kg, i) for c, kg, i in known if (not conc or c in (conc, "")) and (not g or kg in (g, ""))]
    for subset in ([x for x in known if x[0] == conc and x[1] == g], [x for x in known if x[0] == conc or x[1] == g], known):
        ids = {i for _, _, i in subset if con.execute("SELECT 1 FROM catalog WHERE id=?", (i,)).fetchone()}
        if len(ids) == 1:
            return perfume(con, ids.pop())
        if len(ids) > 1:
            return None
    return None


def stats(con):
    one = lambda sql: con.execute(sql).fetchone()[0]
    return {
        "perfumes": one("SELECT COUNT(*) FROM catalog"),
        "withConfirmedNotes": one("SELECT COUNT(*) FROM catalog WHERE confirmed > 0"),
        "fromSeveralShops": one(f"SELECT COUNT(*) FROM catalog WHERE shops >= {CONFIRM_SHOPS}"),
        "toReview": one("SELECT COUNT(*) FROM catalog WHERE review != '[]'"),
        "brands": one("SELECT COUNT(DISTINCT brand) FROM catalog"),
        "updated": one("SELECT MAX(updated) FROM catalog"),
        "fromOpenBeautyFacts": one(f"SELECT COUNT(*) FROM catalog WHERE data LIKE '%\"{obf.SOURCE}\"%'"),
        "license": "ODbL-1.0",
        "attribution": obf.ATTRIBUTION,
    }
