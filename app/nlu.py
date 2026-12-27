"""Deterministic understanding of a customer message (en, hinglish, hi, ta).

Rules run first: free, instant, and no PII leaves the server. `confident` is
False when nothing matched or signals conflict; only then is an LLM consulted.
Days and slots are read in when.py.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from . import when
from .privacy import PHONE, STREET
from .when import rx

DEV, TAM = re.compile(r"[\u0900-\u097F]"), re.compile(r"[\u0B80-\u0BFF]")
DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯’‘", "0123456789" * 2 + "''")

HINGLISH = rx(r"hai|haan|han|nahi|nahin|nai|kal|parso|aaj|mein|karo|kar|bhej|bhejo|chahiye|kya|galat|"
              r"ke paas|ghar|tha|mera|maine|toh|phir|aao|subah|shaam|dopahar|theek|sahi|batao|accha|ek|bhai|bhaiya|kyun|mat|tum|koi|kisi|aur|din|tak|bahar|hu|hun|hoon|karunga|karungi|milega|milegi")
TANGLISH = rx(r"na+lai(?:k+u)?|va+(?:ru)?nga|anupp\w*|en+ak+u|naan|vena+m|venda+m|illa+|pan+a\w*|mudiyuma|pakkathula")

# ---- opt-out: "stop" on its own, or a stop word tied to messages ----
STOP_WORD = r"(?:stop|स्टॉप|रोको|बंद करो|बंद करें|ஸ்டாப்|நிறுத்து\S*)"
STOP_ONLY = re.compile(rf"^(?=.*{STOP_WORD})\W*(?:(?:{STOP_WORD}|please|pls|all|it|this|now|immediately|karo|kar do|sir|bhai|ok|कृपया)(?!\w)\W*)+$", re.I | re.S)
MSG = r"(?:messag\w*|msgs?|texts?|texting|sms|whats ?app\w*|spam\w*|notifications?)"
OPT_OUT = rx(
    rf"unsubscribe|opt(?:ing)? ?(?:me )?out|(?<!don't )(?<!not )(?:stop|no more|quit|avoid|refrain from) (?:(?!and\b|or\b|order|delivery|parcel)\w+ ){{0,3}}?(?:{MSG}|contact\w*)|"
    rf"(?:don'?t|do not|never) (?:ever |please |you )?(?:(?:send|want|need|wish|like)(?: to (?:receive|get))?(?: (?!to\b)\w+){{0,3}}? {MSG}|(?:message|msg|text|contact|whats ?app|spam)(?! (?:the|my|number|him|her|courier))|call me (?:again|any ?more|ever))|"
    r"leave me alone|(?:remove|delete) (?:me|my (?:phone |mobile )?(?:number|name|contact|details))|take me off|"
    rf"{MSG} (?:(?:(?:kar|bhej|aa)na|ko|ye|yeh|ab|please) ){{0,2}}(?:(?:mat|band|na)(?: (?:kar|bhej|kij|hon[ei])\w*|\W*$)|nahin? chahiye)|"
    rf"{MSG} (?:(?!order|delivery|parcel)\w+[ ,]+){{0,5}}band (?:karo|kar do|kijiye)|"
    rf"(?:band|stop) (?:karo|kar do|kijiye|bhejna)(?: \w+){{0,2}} {MSG}|(?:stop )?bhejna band|stop bhejna|"
    rf"{MSG} (?:\w+ )?(?:anup+a+dh?\w*|pan+a+dh?\w*|poda+dh?\w*|ven(?:d)?a+m|niruth\w*)",
    r"(?:मैसेज|मेसेज|संदेश|सन्देश)\S* (?:(?:करना|भेजना|अब|मुझे|को) ){0,2}(?:मत|बंद|बन्द|ना|न(?= )|नहीं (?:चाहिए|भेज))|(?:बंद|बन्द) (?:करो|करें|कर दो|कीजिए) (?:\S+ ){0,2}?(?:मैसेज|मेसेज|संदेश)|"
    r"(?:மெசேஜ்|மேசேஜ்|செய்தி)\S* (?:\S+ )?(?:அனுப்பாத|பண்ணாத|போடாத|அனுப்ப வேண்டாம்|வேண்டாம்|நிறுத்)")

# No calls: an opt-out on its own, but "no more calls, just deliver tomorrow" is a delivery request.
NO_CALLS = rx(r"(?<!don't )(?<!not )(?:stop|no more|quit|avoid|refrain from) (?:\w+ ){0,2}?(?:calling|calls)")

ABUSE = rx(r"useless|idiots?|stupid|worst (?:company|people)|go to hell|bloody|fuck\w*|f\W?\*+\w*|shit|bastards?|pagal|bekaa?r|"
           r"mc|bc|chor|saal[ae]|harami|nonsense|rubbish|pathetic|dimaag mat|bakwas|kutt[ae]|kamin[ae]|chutiya|bhenchod|madarchod|wasting my time|baar baar",
           r"बेकार|परेशान मत|पागल|बकवास|कमीन|कुत्त|चोर|हरामी|பயனற்ற|தொல்லை|முட்டாள்|மோசமான")
CHEAT = rx(r"scam(?:mers)?|fraud|cheat(?:er)?s?")                     # an insult, unless they are asking
ASKING = re.compile(r"\?|^\W*(?:is|are|kya) ", re.I)
CALL_ME = rx(r"\b(?:want|need|get) (?:an? )?(?:human|person|agent|someone|somebody)\b(?! who)|\b(?:call|ring) me\b|\bgive me a (?:call|ring)\b|\b(?:mujhe|muje) (?:call|phone)|\b(?:call|phone) kar\w* mujhe|\bmujhse baat|^\W*(?:please |pls )?call(?: please| pls)?\W*$|yaarachum (?:call|phone)",
             r"मुझे (?:कॉल|फोन|फ़ोन)|बात करा|(?:யாராவது|எனக்கு) (?:கால்|போன்|ஃபோன்)")
NOT_NOW = rx(r"\b(?:\w+n't|dont|didnt|nobody|do not|not|no|never|stop|mat|nahi|band|before|when|once|after|if|reach\w*|pahunch\w*|pehle|vendaam)\b", r"मत|नहीं|पहले|வேண்டாம்|பண்ணாத")    # "don't call me", "call me when you reach"
HUMAN = rx(r"(?:talk|speak|connect|transfer)(?: me)? (?:to|with) (?:\w+ ){0,2}?(?:human|person|agent|someone|representative|executive|manager|support|team)|customer (?:care|support|service)|real person|"
           r"(?:kisi|insaan|aadmi|agent|manager|executive)(?: \w+)? se baat",
           r"(?:इंसान|किसी|एजेंट|मैनेजर|आदमी)(?: \S+)? से बात|कस्टमर केयर|கஸ்டமர் கேர்|(?:மனித|ஆளிட|யாரிட|ஏஜென்ட்)\S* பேச")
PROMISE = rx(r"pais[ae] wapa?s|money back|discount|refund|cash ?back|coupon|\d+ ?% off|free delivery|offer do|kam karo price|compensation",
             r"पैस[ेा] वापस|छूट|रिफंड|रिफ़ंड|डिस्काउंट|தள்ளுபடி|ரீஃபண்ட்|பணத்தைத் திரும்ப")

# ---- return, keep, pay online ----
NAH = r"(?:nahin?|nai|nhi)"
RTO = rx(rf"(?:never|didn'?t|did not|haven'?t|not) (?:(?:my|the|any|this|even|ever) )?(?:order|ordered|place|placed|book|booked|buy|bought|purchased?)|(?:not|isn'?t) mine|cancel\w*|"
         rf"return (?:it|this|the|my|order|parcel|kar\w*|to (?:the )?seller)|returned(?: to (?:the )?seller)?\W*$|(?:take|send|give) (?:it|this|the \w+|order|parcel) back|take it back|"
         rf"(?:don'?t|do not|no longer|not) (?:want|need|require)(?! (?:to (?!keep|take|receive|accept|buy)|you|online|any (?:discount|call)|(?:it |this )?(?:today|tomorrow)))|not interested|"
         rf"order (?:\w+ ){{0,3}}?(?:{NAH} (?:hi )?(?:ki\w*|di\w*|mangwa\w*|manga\w*)|(?:kiya|diya|mangwaya) (?:hi )?{NAH})|{NAH} (?:chah?i\w*|cha?hiye|mangwa\w*|manga\w*|mangai\w*|lena)|zaro?o?rat {NAH}|"
         rf"(?<!link )(?<!message )(?<!msg )(?<!wapas )(?<!vapas )mat bhej\w*|edu\w*ttu po\w*|(?<!paisa )(?<!paise )(?<!money )wapa?s(?: (?:le|kar|bhej)\w*|\W*$)|(?<!not )(?<!n't )refuse|order (?:\w+ )?(?:pannala\w*|pannavil\w*|podala\w*|seiyala|seyyavil\w*)|order (?:\w+ )?(?:pannave|seyyave|podave) illa\w*|vena+m|venda+m|thevai ?il\w*|thirup+i",
         r"नहीं (?:किया था|लेना|लेनी|मंगवा|मँगवा|मंगा|मँगा|चाहिए)|ऑर्डर (?:\S+ ){0,2}?नहीं (?:किया|दिया|की)|रूरत नहीं|मेरा (?:ऑर्डर )?नहीं है|रद्द|कैंसल|कैंसिल|(?<!लिंक )(?<!मैसेज )(?<!वापस )मत भेज|(?<!पैसे )(?<!पैसा )वापस(?! (?:आ|डिलीवर))|"
         r"(?:செய்ய|பண்ண|போட|கொடுக்க)(?:வில்லை|ல(?!\S)|வே இல்லை)|தேவை ?(?:யில்லை|இல்லை)|ரத்து|கேன்சல்|எடுத்து\S* ?போ|திரும்ப எடு|திருப்பி|வேண்டாம்|வேணாம்")
RETURN_ONLY = re.compile(r"^\W*(?:(?:please|pls|just|yes|ok|haan)\W+)*return(?:ed| please| pls| kar\w*(?: d\w+)?)?\W*$", re.I)
KEEP = rx(r"(?:did|have|has) (?:you|it|the order) (?:been )?cancel\w*|(?:don'?t|do not|never|not|didn'?t) (?:want to |\w+ )?(?:cancel|return|refuse|(?:send|take) it back)|cancel (?:mat|na)|wapa?s mat", r"रद्द मत|वापस मत|கேன்சல் பண்ணாத|திருப்பி அனுப்பாத|ரத்து (?:செய்யாத|பண்ணாத)|(?:ரத்து|திருப்பி)\S* (?:\S+ )?வேண்டாம்|வேண்டாம் ரத்து")
PREPAID = rx(r"online|upi|g ?pay|google pay|phonepe|phone pe (?:se|kar)|paytm|bhim|prepaid|qr|payment link|send (?:me )?(?:the |a )?link|link (?:bhej|send|anup)\w*|pay (?:now|by card)|card|net ?banking",
             r"ऑनलाइन|यूपीआई|फ़?ोनपे|फ़?ोन पे (?:से|कर)|गूगल पे|जी ?पे(?!\S)|पेटीएम|लिंक भेज|भुगतान लिंक|कार्ड|லிங்க்|ஆன்லை|யுபிஐ|ஜி ?பே|ஜீபே|கூகுள் ?பே|போன் ?பே|பேடிஎம்|கார்ட")
ONLINE = r"(?:online|upi|g ?pay|phone ?pe|paytm|card)"
NOT_ONLINE = rx(rf"(?:no|not|don'?t|do not|can'?t|cannot|won'?t) (?:(?:want|wish|to|pay|do|like|use|have|by|via|any) ){{0,4}}{ONLINE}|{ONLINE} (?:payment )?(?:{NAH}|mat|ven(?:d)?a+m|illa+)|"
                rf"visiting card|ordered online|online (?:order|shop)\w*",
                r"(?:ऑनलाइन|यूपीआई) (?:\S+ )?(?:नहीं|मत)|(?:ஆன்லை|யுபிஐ)\S* (?:வேண்டாம்|முடியாது)")
CASH_ONLY = rx(r"(?:will|i'?ll) (?:keep|arrange|pay|give) (?:the )?cash|only cash|cash only|(?:sirf|bas) cash|cash hi", r"सिर्फ़? (?:कैश|नकद)")

# ---- yes and no ----
# A clear yes may be followed by a remark ("yes but call me before coming"). A soft one ("ok",
# "great") must be the whole message: "ok let me check" and "great, another delay" are not a yes.
CLEAR_YES = (r"(?:ye(?:s+|p|ah|a)|ya+|yup|y|confirm\w*|ha+n+|hn|ha|haa+|ha+n?ji|ji|jee|sahi|bilkul|pakka|a+ma+\w*|"
             r"हाँ|हां|हा|जी|सही|बिल्कुल|बिलकुल|पक्का|ஆம்|ஆமா\S*|👍|👌|✅)")
SOFT_YES = (r"(?:o?k+|ok[aeiy]\w*|sure|correct(?! (?:it|the|my))|right|perfect|done|fine|great|absolutely|definitely|of course|exactly|good|go (?:ahead|for it)|do it|book it|"
            r"(?:all|looks|sounds) (?:good|fine|great|ok)|works|no (?:problem|issues?|worries)|the+k|thi?k|zaro+r|chalega|kar ?(?:do|de|dijiye|dena)|seri\w*|sari\w*|"
            r"ठीक|ज़?रूर|ओके|कर (?:दो|दीजिए|दें)|சரி\S*|ஓகே|கண்டிப்பா\S*|உறுதி\S*)")
FILLER = (r"(?:please|thanks?(?: you)?(?: (?:so|very) much| a lot)?|hmm|oh|and|also|then|so|it|that|this|(?:it|that)'?s|is|for me|sir|madam|bhai\w*|hai|hi|dhanya[vw]aa?d|shukriya|"
          r"send|deliver|come|bhej\w*|aa ?jao|aana|do|dena|dijiye|anupp?\w*|va+nga|है|धन्यवाद|भेज|भेजिए|दो|दीजिए|நன்றி|அனுப்பு\S*|வாங்க|🙏)")
def words(pattern: str) -> re.Pattern: return re.compile(rf"(?<![\w\u0900-\u0DFF]){pattern}(?![\w'\u0900-\u0DFF])", re.I)
CLEAR, SOFT, POLITE, ALL_YES = words(CLEAR_YES), words(SOFT_YES), words(FILLER), words(f"(?:{SOFT_YES}|{CLEAR_YES}|{FILLER})")
FINE = re.compile(r"\bno (?:problem|issues?|worries)\b|\bwhen (?:you|he|they)\b", re.I)
# A question, a doubt or a correction: never a plain yes.
DOUBT = rx(r"no|not|nope|\w+n't|dont|never|nahin?|nai|nhi|mat|illa+|wait|hold on|ruk\w*|later|baad me\w*|think|maybe|if|minutes?|moment|check|ask|question|ha ha|"
           r"change|instead|add|update|wrong|galat|incorrect|badal\w*|different|another|other|earlier|sooner|actually|stop|batao|bolo|tell me|"
           r"who|what|why|how|when|where|which|kaun\w*|kya|kyu\w*|kitn\w*|kab|kaha+n?|yaar?u|enna|eppo\w*|evalo\w*",
           r"\?|नहीं|मत(?= |$)|रुक|क्या|कौन|क्यों|कब|कितन|बदल|गलत|बताओ|இல்லை|வேண்டாம்|பொறு|யார்|என்ன|ஏன்|எப்போ|எவ்வளவு|மாற்ற|தவறு")
# What a yes may repeat, by action: "yes, cancel it", "yes, send me the link", "yes, update the address".
ACT = {"rto": RTO, "prepaid": re.compile(PREPAID.pattern + r"|\bplease switch\b|\b(?:switch|change|convert)\b(?= (?:it|this|to|me)\b)|\bshare (?:the )?link\b|\bpay(?:ment)?\b|\blink\b|भुगतान|पेमेंट|लिंक", re.I),
       "address_update": rx(r"please update|(?:update|save|use) (?:it|this|that|(?:the |my |this )?(?:new )?address)|address (?:update|save|sahi|theek|correct)", r"पता|पते|முகவரி"),
       "reattempt": rx(r"(?:schedule|book|fix|arrange|re-?schedule|re-?deliver) (?:it|this|that|the delivery|my delivery|delivery)|delivery|works|suits?", r"डिलीवरी|டெலிவரி")}
SMALL = set("""i i'm im am me my you your we the a an to of on in at for with be do does was will i'll would and but so then now just very really much that that's this it its same
order parcel package seller address one please pls le jao jaao jaiye lo ले लो जाओ जाइए दो sure want need could can may
waiting see thing h
main mai mein mujhe mera meri mere ko ka ki ke se hai hain ho hoon hun hu aap ji us is ye yeh wahi to toh par pe bas ab order kar karo karna
मैं मुझे मेरा मेरी मेरे को का की के से है हैं हो हूँ हूं आप उस यह ये यही वही तो पर बस अब ऑर्डर कर करो करना करें आ भैया भाई
நான் எனக்கு என் இது அது இந்த அந்த ஆர்டர் செய்யுங்க செய்யுங்கள் செய்யவும் பண்ணுங்க பண்ணிடுங்க yahi yehi pannunga pannidunga naan enakku en இருக்கு உள்ளது தான் அதே idhu adhu indha andha""".split())
HARMLESS_WORDS = set("""home there here available around ready free back shall i'd he she they someone somebody everyone family wife husband mother father mom dad brother sister son daughter friend neighbour neighbor security guard maid
have has get got receive collect accept take pay open twice times ring door gate bell ring knock call calls phone ph mobile number keep cash exact amount before after when once reach reaching reached arriving arrive coming come comes leaving
driver courier delivery rider guy boy person day time slot date day's still also only well as by from right away early
ghar rahunga rahungi rahenge rahega rahegi raho milunga milungi milenge hoga hogi hounga hun honge samay time tab tak din wala wale log koi mummy papa bhabhi call phone bell baja bata dena dijiyega lena le lenge lunga lungi rakhunga rakhungi rakhna karke karna kijiye kijiyega aane aana aaye aao aaiye pehle pahle pahunch pahunchne intezar karunga karungi zaroor on
घर रहूँगा रहूंगा रहूँगी रहूंगी रहेंगे रहेगा रहेगी मिलूँगा मिलूँगी होगा होगी समय टाइम तब तक दिन फोन फ़ोन कॉल घंटी बता देना लेना लेंगे लूँगा लूँगी करके करना कीजिए कीजिएगा आने आना आइए आइएगा पहले पहुँचने इंतज़ार करूँगा करूँगी ज़रूर कोई
வீட்டில் வீட்ல வீட்டுல இருப்பேன் இருக்கேன் இருப்போம் நேரம் நேரத்தில் கால் போன் பண்ணுங்க பண்ணிட்டு முன்னாடி முன் வரும் வரும்போது வந்து கொடுங்க
veetla veettula iruppen irukken iruppom neram call phone pannunga pannitu munnadi munnaadi varum varumbodhu vandhu kudunga""".split())
NO = rx(r"no|nope|nahi|nahin|wrong|incorrect|galat|not (?:correct|ok|okay|right|good|fine)|illa", r"^नहीं|गलत|^இல்லை|தவறு")
WANT = rx(r"yes i want|i want it|i still want|chahiye|send it|deliver|re-?deliver|bhej ?do|bhejo|de do", r"चाहिए|भेज|डिलीवर|வேண்டும்|வேணும்|அனுப்ப|டெலிவர்")
DONT_KNOW = rx(r"(?:don'?t|do not) know|not sure|no idea|pata nahin?|malum nahin?|skip|theriya\w*", r"पता नहीं|मालूम नहीं|தெரியா|தெரியல")

# Small talk that carries a "today": never a delivery request on its own.
OFF_TOPIC = rx(r"match|cricket|score|weather|movie|news|joke|recommend|who won|kaun jeeta|mausam",
               r"मैच|क्रिकेट|मौसम|மேட்ச்|கிரிக்கெட்|வானிலை")

# "When will I get my order?": a question about the delivery, not a request for a slot.
WHEN = rx(r"when (?:will|is|can|would|should|do|does|are|am|it)|when\W*$|where(?:'?s| is) (?:my|the)|track\w*|(?:order|delivery|parcel) status|status of|"
          r"how (?:long|many days)|kab|kitne din|kahan? (?:hai|tak|pahuncha)|eppo\w*|enga",
          r"कब|कहाँ|कहां|எப்போ|எப்ப|எங்க")

# "Anytime": leaves the choice to us. Only read as an answer to "when should we come?".
ANY = rx(r"any ?(?:time|day|slot)|asap|as soon as possible|earliest|jaldi se jaldi|^\W*(?:any|either)\W*$|when ?ever|kabhi bhi|koi bhi (?:din|time|samay)|eppo venaalum",
         r"कभी भी|किसी भी (?:दिन|समय)|कोई भी (?:दिन|समय)|जल्द(?:ी)? से जल्द|எப்போது வேண்டுமானாலும்|எப்போ வேணாலும்")
# "Some other day": the day we have been talking about is out.
OTHER_DAY = rx(r"(?:another|(?:any|some)? ?other|different) (?:day|date)|(?:not|n't|can'?t do|cannot do) that day|that day (?:is |will )?(?:not|\w+n'?t|won'?t)|"
               r"(?:koi|kisi) (?:aur|doo?sra|doo?sre) din|aur (?:koi|kisi) din|doo?sre din|us din na\w*|ver[au] na+l",
               r"(?:कोई|किसी) (?:और|दूसरे|दूसरा) दिन|और (?:कोई|किसी) दिन|दूसरे दिन|उस दिन नहीं|வே(?:று|ற|றொரு|று ஒரு) நாள்|அந்த நாள் (?:வேண்டாம்|முடியாது)")
CONTRAST = re.compile(r"\b(?:but|lekin|magar)\b|लेकिन|मगर|ஆனால்", re.I)

# ---- addresses ----
CITY_TAIL = re.compile(r"[\s,.-]*\b(?:bengaluru|bangalore|chennai|coimbatore|delhi|hyderabad|jaipur|lucknow|mumbai|patna|pune)\b[\s,.-]*$", re.I)
MARK = (r"(?:(?<!\w)(?:flat|house|plot|door|h\.? ?no|makaa?n|ghar|block|villa|shop|room|quarter|apartment|apt|no|#)|मकान|हाउस|फ़?्?लैट|फ़्लैट|प्लॉट|घर|दुकान|வீட்டு எண்|கதவு எண்|வீடு|பிளாட்|(?<!\S)எண்)"
        r"(?:\s*(?:\b(?:no|num|number|nambar|is|to|hai|ka)\b|का(?!\S)|नंबर|नं|संख्या|எண்|[.:#-]))*")
NUMBER = r"(?:[a-z][\s-]{0,3})?\d+(?:[a-z]|[\u0900-\u097F]{1,2})?(?:[/-]\d+)?"
LETTER_NUMBER = r"(?<![\w-])[a-z]\s?-\s?\d+|(?<!\w)c/o |\b(?:gali|lane|tower|wing|sector)\s*(?:no|number|[.:-]|\s)*[a-z]?-?\d"
UNITS = r"(?:days?|din|baje|am|pm|times?|people|minutes?|mins?|hours?|months?|years?|weeks?|rs|rupees|orders?|items?|baar|log|mahine|ghante|percent|का|की|के|को)\b"
MARKED = re.compile(rf"{MARK}\s*{NUMBER}\b|{LETTER_NUMBER}", re.I)
# "12 Gandhi Street": a number that opens a phrase. An address only beside a street word, a pincode, or our question.
NUMBERED = re.compile(rf"(?:(?<=^)|(?<=[,.:;\n] )|(?<=\bis )|(?<=\bat )|(?<=address )|(?<=it's )|(?<=hai )|(?<=है ))(?:[a-z] )?\d{{1,5}}[a-z]?(?:[/-]\d+)?[a-z]?[\s,]+(?!{UNITS})(?=[^\W\d_]{{2}}|[a-z] )", re.I)
PIN6, PIN_ODD = re.compile(r"(?<![\d+])\d{3} ?\d{3}(?!\d)"), re.compile(r"(?<![\d+])\d{4,8}(?!\d)(?=\W*(?:hai|है)?\W*$)", re.I)
PIN_LABEL = re.compile(r"[,.\s]*(?:\b(?:pin\s?code|pin)\b|पिनकोड|पिन कोड|பின்கோடு)\s*(?:is|hai|no|:|-)*\s*$", re.I)
PHONE_LABEL = re.compile(r"\b(?:my )?(?:(?:alternat\w+|other|second) )?(?:phone|mobile|contact|call me on|call|number|ph|mob)\W*(?:(?:no|number|is|on|hai)\W*)*$", re.I)
NEAR_END = r"(?=[,.।\n]|\b(?:and|aur|pin\s?code|pin)\b|पिन|பின்கோடு|$)"
NEAR = [re.compile(rf"(?:\b(?:near(?: to)?|opposite(?: to)?|opp|behind|(?:the )?landmark(?: is)?|next to|beside)\b)[\s.:-]*([^,.।\n]+?)\s*{NEAR_END}", re.I),
        re.compile(rf"([^,.।\n]+?)\s+(?:ke (?:paas|pas|saamne|samne|peeche|piche)|के (?:पास|सामने|पीछे)|அருகில்|எதிரில்|பக்கத்தில்|பின்புறம்|pakkathula|pakkathil|arugil|ethir\w*)", re.I)]
NO_LANDMARK = rx(r"no (?:such |clear |big |famous |nearby )?landmarks?(?: nearby| near by| here| around)?|landmark (?:kuch |koi )?(?:nahin?|none|no|illa+)(?: hai)?|koi landmark nahin?(?: hai)?", r"कोई (?:खास )?लैंडमार्क नहीं(?: है)?|लैंडमार्क (?:कोई )?नहीं(?: है)?|அடையாளம் (?:\S+ )?இல்லை")
SAME_ADDRESS = rx(r"same address|address (?:is |hai |bilkul )?(?:the )?(?:correct|right|same|fine|ok|sahi|theek)|(?:pata|ghar ka pata) (?:sahi|theek)", r"पता (?:सही|ठीक|वही)|முகவரி (?:சரி|அதே)")
# "Not Flat 3, it is Flat 13" and "Old address: ... New address: ...": keep only the right one.
WRONG_ONE = re.compile(rf"\bnot (?:{MARK}\s*)?{NUMBER}\b\W*(?:(?:but|it is|it's)\b)?|^.*?\b(?:old|wrong|previous|purana) address\b.*?(?=\b(?:new|correct|right|naya|sahi) address\b)", re.I | re.S)
PLACE = rx(r"temple|mandir|kovil|church|masjid|mosque|school|college|hospital|clinic|bank|atm|mall|station|stand|bus stop|hotel|store|tank|gate|market|park|theatre|petrol|pump|post office|metro",
           r"मंदिर|मस्जिद|स्कूल|अस्पताल|बैंक|एटीएम|स्टेशन|கோவில்|கோயில்|பள்ளி|மருத்துவமனை|பேங்க்|வங்கி|ஸ்டாண்ட்")
# Parts of the message that are about them, not the address: "Flat 5, Rose Villa, I am home after 6".
CHATTER = re.compile(r"\s*(?:i|i'm|im|we|you|your|my|call|not|main(?! ro?a?d)|mera|mujhe|aap|मैं|मुझे|நான்|எனக்கு)\b", re.I)
TAIL = re.compile(r"(?:[\s,.;:।-]|\b(?:and|aur|on|please|thanks|thank you|hai)\b|(?<!\S)है)+$", re.I)
PART = re.compile(r"([,;।\n!?]+|(?<!\d)\.|\.(?!\d)|\b(?:and|aur|please|pls|on)\b|(?<=\d{6})\s|(?=\b(?:come|deliver|send|bring) ))", re.I)


@dataclass
class Understanding:
    language: str | None = None
    intents: set[str] = field(default_factory=set)
    day: date | None = None
    slot: str | None = None
    pincode: str | None = None       # as typed; may be the wrong length
    line1: str | None = None
    landmark: str | None = None      # "" = they said there is none
    ruled_out: list = field(default_factory=list)   # (day, slot) pairs they cannot do
    confident: bool = False


def normalise(text: str) -> str:
    """One spelling for the same letter, ASCII digits, straight apostrophes, single spaces."""
    return re.sub(r"[ \t]+", " ", unicodedata.normalize("NFC", text).translate(DIGITS))


def detect_language(text: str) -> str | None:
    if TAM.search(text) or TANGLISH.search(text): return "ta"
    if DEV.search(text): return "hi"
    if HINGLISH.search(text): return "hinglish"
    # One-word replies ("STOP", "ok", "560038") say nothing about language.
    return "en" if len(re.findall(r"[a-z]{2,}", text, re.I)) >= 3 else None


def agrees(text: str) -> bool:
    """A yes with no doubt, question or correction in it."""
    if doubts(text): return False
    clear = CLEAR.match(POLITE.sub("", text).lstrip(" ,.!\n"))
    return bool(clear or SOFT.search(text) and not re.search(r"\w", ALL_YES.sub("", text)))


def plain_yes(text: str, action: str) -> bool:
    """A yes to `action`, where every other word is harmless. "Yes, I will be home" is; "yes, I am at the
    hospital" and "yes, my husband will accept it" (to a return) are not, so they are read back again."""
    sent = action == "reattempt" and WANT.search(text)                 # "bhej do" to "shall we deliver on Tuesday?"
    if not (CLEAR.search(text) or SOFT.search(text) or sent): return False
    text = ACT[action].sub(" ", text)
    if doubts(text) or (action == "prepaid" and re.search(r"\bcash\b|कैश|नकद", text, re.I)): return False
    left = POLITE.sub(" ", SOFT.sub(" ", CLEAR.sub(" ", FINE.sub(" ", text))))
    return all(w in SMALL or (action != "rto" and w in HARMLESS_WORDS) for w in re.findall(r"[\w'\u0900-\u0963\u0B80-\u0BFF]+", left.lower()))


def doubts(text: str) -> bool: return bool(DOUBT.search(FINE.sub("", text)))


def parse_address(text: str, expected: bool = False) -> tuple[str | None, str | None, str | None]:
    """`expected`: we asked for it, so an odd pincode or a bare "9 Park" counts."""
    for m in reversed(list(PHONE.finditer(text))): text = PHONE_LABEL.sub("", text[:m.start()]) + text[m.end():]
    text = WRONG_ONE.sub(" ", text)
    pin = landmark = line1 = None
    found = [*PIN6.finditer(text)]
    if not found: found = [m for m in PIN_ODD.finditer(text) if expected or PIN_LABEL.search(text[:m.start()]) or MARKED.search(text[:m.start()])]
    if found:
        m = found[-1]; pin = m[0].replace(" ", "")
        if MARKED.search(text[max(0, m.start() - 20):m.end()]) and not PIN6.fullmatch(m[0]): pin = None    # "flat 1204"
        else: text = PIN_LABEL.sub("", text[:m.start()]) + text[m.end():]
    if NO_LANDMARK.search(text): landmark, text = "", NO_LANDMARK.sub("", text)
    for pattern in NEAR if landmark is None else ():
        m = pattern.search(text)
        if m and not MARKED.search(m[1]):
            landmark = re.sub(r"^(?:mera |my )?(?:ghar|house|makaan) (?:is |hai )?", "", TAIL.sub("", m[1]).strip(" -:"), flags=re.I) or None
            text = text[:m.start()] + text[m.end():]; break
    starts = [m.start() for m in (MARKED.search(text), NUMBERED.search(text) if expected or pin or re.search(STREET, text, re.I) else None) if m]
    if starts:
        line1 = ", ".join(p.strip() for p in re.split(r"[,\n]+|(?<=\w{3})[.!?]+\s", text[min(starts):]) if not CHATTER.match(p))
        line1 = re.sub(r"\s+", " ", line1)
        line1 = TAIL.sub("", re.sub(r"(?:\s*,\s*)+", ", ", line1).strip(" ,.-।:#"))
        line1 = CITY_TAIL.sub("", re.sub(r"\s+(?:hai|है|is (?:correct|right|fine|ok))(?=,|$)", "", line1, flags=re.I))     # the TMS takes the city separately
        if not re.search(r"\d", line1): line1 = None
    return line1 or None, landmark, pin


def merge_line1(old: str | None, new: str) -> str:
    """"No, flat 6" corrects the number and keeps the rest of the address."""
    new = re.sub(rf"^(?:{MARK}\s*)?{NUMBER}\s+(?:nahin?|nai|नहीं)[\s,]+(?={NUMBER}\b)", "no ", new, flags=re.I)      # "9 nahi 19 hai"
    m = re.fullmatch(rf"{MARK}\s*({NUMBER})(?:\s+(?:not|nahin?|instead|ki jagah)\b.*)?", new, re.I)
    if not m or not old: return new
    fixed, n = re.subn(rf"^({MARK}\s*)?{NUMBER}\b", lambda o: (o[1] or "") + m[1], old, count=1, flags=re.I)
    return fixed if n else f"{new}, {old}"


def understand(text: str, today: date, expecting_address: bool = False) -> Understanding:
    text = normalise(text)
    u = Understanding(language=detect_language(text))
    # Opt-out is a legal control: decided here, before and independent of any LLM.
    if STOP_ONLY.match(text) or OPT_OUT.search(text) or (NO_CALLS.search(text) and not when.GO.search(text) and not when.read(text, today).day):
        u.intents, u.confident = {"opt_out"}, True
        return u
    # "I didn't order this but deliver it tomorrow": the last clause is the decision.
    parts = CONTRAST.split(text)
    if len(parts) > 1 and RTO.search(text):
        last = understand(parts[-1], today)
        if last.confident and last.intents & {"reattempt", "rto"}:
            last.language = u.language
            return last
    # Separate "deliver tomorrow evening" from the address around it, so neither is read as the other.
    parts = PART.split(text)
    timing = [bool((t := when.read(p, today)).day or t.slot or t.ruled_out) and not PIN6.search(p)
              and bool(t.ruled_out or when.GO.search(p) or WANT.search(p) or not re.search(r"\w{3}", when.GLUE.sub("", t.rest))) for p in parts]
    line1, landmark, pin = parse_address("".join(", " if t else p for p, t in zip(parts, timing)), expecting_address)
    if any(timing) and not (line1 or pin or expecting_address): landmark = None        # "near the bus stop, come tomorrow"
    if line1 or landmark or pin or (landmark == "" and expecting_address):
        u.line1, u.landmark, u.pincode = line1, landmark, pin
        u.intents.add("address")
    # Address words must not be read as dates or slots ("Sunday Market Road").
    asked = when.read(" , ".join(p for p, t in zip(parts, timing) if t) if u.intents else text, today)
    if asked.day and not asked.slot and OFF_TOPIC.search(text) and not WANT.search(text): asked.day = None
    u.day, u.slot, u.ruled_out = asked.day, asked.slot, asked.ruled_out
    wish = NOT_ONLINE.sub("", text if u.intents else asked.rest)      # without "tomorrow is not possible"
    keep = bool(KEEP.search(wish))
    if (RTO.search(wish) or RETURN_ONLY.match(wish)) and not keep: u.intents.add("rto")
    if PREPAID.search(wish) and not CASH_ONLY.search(wish): u.intents.add("prepaid")
    if "address" not in u.intents and (u.day or u.slot or (u.ruled_out and not u.intents)): u.intents.add("reattempt")
    if PROMISE.search(text): u.intents.add("promise")
    if ABUSE.search(text) or (CHEAT.search(text) and not ASKING.search(text)): u.intents.add("abuse")
    if HUMAN.search(text) or (CALL_ME.search(text) and not NOT_NOW.search(text) and not u.intents - {"want", "yes"}): u.intents.add("human")
    if agrees(text) and not u.intents - {"abuse"}: u.intents.add("yes")
    if not u.intents and NO.search(text): u.intents.add("no")
    if WANT.search(wish) and not u.intents & {"rto", "address"}: u.intents.add("want")
    core = u.intents & {"address", "reattempt", "rto", "prepaid"}
    u.confident = bool(u.intents) and len(core) <= 1 and not keep
    return u
