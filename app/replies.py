"""Every sentence a customer can receive. Fixed text, never model-written,
so the agent cannot promise a refund, discount or free delivery."""
from datetime import date

T: dict[str, dict[str, str]] = {
 "open_CUSTOMER_NOT_REACHABLE": {
  "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). We tried to deliver it but could not reach you. When should we come again: which day, and morning, afternoon or evening? Reply STOP to opt out.",
  "hinglish": "Namaste {name}, Dellivery se {brand} order ({item}) ke baare mein. Hum aaye the par aapse sampark nahi ho paya. Dobara kab aayein: kaunsa din, aur subah, dopahar ya shaam? Message band karne ke liye STOP likhein.",
  "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में। हम आए थे पर आपसे संपर्क नहीं हो पाया। दोबारा कब आएँ: कौन सा दिन, और सुबह, दोपहर या शाम? संदेश बंद करने के लिए STOP लिखें।",
  "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. டெலிவரிக்கு வந்தோம், உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது வரலாம்: எந்த நாள், காலை, மதியம் அல்லது மாலை? செய்திகளை நிறுத்த STOP என அனுப்பவும்."},
 "open_ADDRESS_ISSUE": {
  "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). We could not find your address. Please send the house number and street, a landmark, and the 6-digit pincode. Reply STOP to opt out.",
  "hinglish": "Namaste {name}, Dellivery se {brand} order ({item}) ke baare mein. Humein aapka address nahi mila. Ghar ka number aur gali, landmark, aur 6 digit ka pincode bhejein. Message band karne ke liye STOP likhein.",
  "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में। हमें आपका पता नहीं मिला। घर का नंबर और गली, लैंडमार्क, और 6 अंकों का पिनकोड भेजें। संदेश बंद करने के लिए STOP लिखें।",
  "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண், தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு அனுப்பவும். செய்திகளை நிறுத்த STOP என அனுப்பவும்."},
 "open_FUTURE_DELIVERY_REQUESTED": {
  "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). You asked us to deliver later. Which day suits you, and morning, afternoon or evening? Reply STOP to opt out.",
  "hinglish": "Namaste {name}, Dellivery se {brand} order ({item}) ke baare mein. Aapne baad mein delivery ke liye kaha tha. Kaunsa din theek rahega, aur subah, dopahar ya shaam? Message band karne ke liye STOP likhein.",
  "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में। आपने बाद में डिलीवरी के लिए कहा था। कौन सा दिन ठीक रहेगा, और सुबह, दोपहर या शाम? संदेश बंद करने के लिए STOP लिखें।",
  "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. பிறகு டெலிவரி செய்யச் சொன்னீர்கள். எந்த நாள் வசதி, காலை, மதியம் அல்லது மாலை? செய்திகளை நிறுத்த STOP என அனுப்பவும்."},
 "open_COD_NOT_READY": {
  "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, Rs {amount}). Cash was not ready at delivery. Would you like to pay online instead, or should we come again with cash on delivery? Reply STOP to opt out.",
  "hinglish": "Namaste {name}, Dellivery se {brand} order ({item}, Rs {amount}) ke baare mein. Delivery ke time cash ready nahi tha. Online pay karna chahenge, ya hum cash ke liye dobara aayein? Message band karne ke liye STOP likhein.",
  "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर ({item}, Rs {amount}) के बारे में। डिलीवरी के समय नकद तैयार नहीं था। ऑनलाइन भुगतान करना चाहेंगे, या हम नकद के लिए दोबारा आएँ? संदेश बंद करने के लिए STOP लिखें।",
  "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, Rs {amount}) பற்றி Dellivery. டெலிவரியின்போது பணம் தயாராக இல்லை. ஆன்லைனில் செலுத்த விரும்புகிறீர்களா, அல்லது பணத்திற்கு மீண்டும் வரலாமா? செய்திகளை நிறுத்த STOP என அனுப்பவும்."},
 "open_CUSTOMER_REFUSED": {
  "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). It was not accepted at delivery. Do you still want it, or should we return it to the seller? Reply STOP to opt out.",
  "hinglish": "Namaste {name}, Dellivery se {brand} order ({item}) ke baare mein. Delivery ke time order liya nahi gaya. Aapko yeh chahiye, ya hum seller ko wapas bhej dein? Message band karne ke liye STOP likhein.",
  "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में। डिलीवरी के समय ऑर्डर नहीं लिया गया। आपको यह चाहिए, या हम विक्रेता को वापस भेज दें? संदेश बंद करने के लिए STOP लिखें।",
  "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery. டெலிவரியின்போது ஆர்டர் ஏற்கப்படவில்லை. உங்களுக்கு இது வேண்டுமா, அல்லது விற்பனையாளருக்குத் திருப்பி அனுப்பலாமா? செய்திகளை நிறுத்த STOP என அனுப்பவும்."},
 "ask_slot": {
  "en": "Which day should we deliver, and morning, afternoon or evening? Available days: {days}.",
  "hinglish": "Kis din deliver karein, aur subah, dopahar ya shaam? Available din: {days}.",
  "hi": "किस दिन डिलीवर करें, और सुबह, दोपहर या शाम? उपलब्ध दिन: {days}।",
  "ta": "எந்த நாள் டெலிவரி செய்யலாம், காலை, மதியம் அல்லது மாலை? கிடைக்கும் நாட்கள்: {days}."},
 "ask_time": {
  "en": "What time on {day} suits you: {slots}?",
  "hinglish": "{day} ko kis time aayein: {slots}?",
  "hi": "{day} को किस समय आएँ: {slots}?",
  "ta": "{day} அன்று எந்த நேரம் வரலாம்: {slots}?"},
 "ask_day": {
  "en": "Which day should we deliver in the {slot}? Available days: {days}.",
  "hinglish": "{slot} ke time kis din deliver karein? Available din: {days}.",
  "hi": "{slot} के समय किस दिन डिलीवर करें? उपलब्ध दिन: {days}।",
  "ta": "{slot} நேரத்தில் எந்த நாள் டெலிவரி செய்யலாம்? கிடைக்கும் நாட்கள்: {days}."},
 "bad_day": {
  "en": "Sorry, we cannot deliver then. Available days: {days}. Which one, and morning, afternoon or evening?",
  "hinglish": "Sorry, us samay delivery nahi ho sakti. Available din: {days}. Kaunsa din, aur subah, dopahar ya shaam?",
  "hi": "माफ़ कीजिए, उस समय डिलीवरी नहीं हो सकती। उपलब्ध दिन: {days}। कौन सा दिन, और सुबह, दोपहर या शाम?",
  "ta": "மன்னிக்கவும், அப்போது டெலிவரி செய்ய முடியாது. கிடைக்கும் நாட்கள்: {days}. எந்த நாள், காலை, மதியம் அல்லது மாலை?"},
 "ask_line1": {
  "en": "Please send your house or flat number with the street or area.",
  "hinglish": "Apna ghar ya flat number, gali ya area ke saath bhejein.",
  "hi": "अपना घर या फ्लैट नंबर, गली या इलाके के साथ भेजें।",
  "ta": "உங்கள் வீட்டு எண்ணைத் தெரு அல்லது பகுதியுடன் அனுப்பவும்."},
 "ask_landmark": {
  "en": "Please share a nearby landmark (or reply NO if there is none).",
  "hinglish": "Paas ka koi landmark batayein (nahi hai to NO likhein).",
  "hi": "पास का कोई लैंडमार्क बताएँ (नहीं है तो NO लिखें)।",
  "ta": "அருகிலுள்ள அடையாளத்தைச் சொல்லவும் (இல்லையென்றால் NO என அனுப்பவும்)."},
 "ask_pincode": {
  "en": "Please send the 6-digit pincode.", "hinglish": "6 digit ka pincode bhejein.",
  "hi": "6 अंकों का पिनकोड भेजें।", "ta": "6 இலக்க பின்கோடை அனுப்பவும்."},
 "bad_pincode": {
  "en": "Pincode {pincode} does not look right. A pincode has 6 digits. Please send the correct one.",
  "hinglish": "Pincode {pincode} sahi nahi lag raha. Pincode 6 digit ka hota hai. Sahi pincode bhejein.",
  "hi": "पिनकोड {pincode} सही नहीं लग रहा। पिनकोड 6 अंकों का होता है। सही पिनकोड भेजें।",
  "ta": "பின்கோடு {pincode} சரியாகத் தெரியவில்லை. பின்கோடு 6 இலக்கங்கள் கொண்டது. சரியானதை அனுப்பவும்."},
 "unserviceable": {
  "en": "We do not deliver to pincode {pincode}. Please check it and send the correct pincode.",
  "hinglish": "Pincode {pincode} par hamari delivery nahi hai. Check karke sahi pincode bhejein.",
  "hi": "पिनकोड {pincode} पर हमारी डिलीवरी नहीं है। जाँच कर सही पिनकोड भेजें।",
  "ta": "பின்கோடு {pincode} பகுதிக்கு டெலிவரி இல்லை. சரிபார்த்து சரியான பின்கோடை அனுப்பவும்."},
 "confirm_reattempt": {
  "en": "Please confirm: deliver on {day}, {slot}. Is that correct?",
  "hinglish": "Confirm karein: delivery {day}, {slot}. Sahi hai?",
  "hi": "कृपया पुष्टि करें: डिलीवरी {day}, {slot}। सही है?",
  "ta": "உறுதிப்படுத்தவும்: டெலிவரி {day}, {slot}. சரியா?"},
 "confirm_address_update": {
  "en": "Please confirm the address: {address}. Is that correct?",
  "hinglish": "Address confirm karein: {address}. Sahi hai?",
  "hi": "कृपया पते की पुष्टि करें: {address}। सही है?",
  "ta": "முகவரியை உறுதிப்படுத்தவும்: {address}. சரியா?"},
 "confirm_prepaid": {
  "en": "Please confirm: switch this order to online payment and receive a payment link. Is that correct?",
  "hinglish": "Confirm karein: order ko online payment par badal dein aur payment link bhejein. Sahi hai?",
  "hi": "कृपया पुष्टि करें: ऑर्डर को ऑनलाइन भुगतान पर बदलें और भुगतान लिंक भेजें। सही है?",
  "ta": "உறுதிப்படுத்தவும்: ஆர்டரை ஆன்லைன் கட்டணத்திற்கு மாற்றி, கட்டண இணைப்பு அனுப்பலாம். சரியா?"},
 "confirm_rto": {
  "en": "Please confirm: cancel the delivery and return this order to the seller. Is that correct?",
  "hinglish": "Confirm karein: delivery cancel karke order seller ko wapas bhej dein. Sahi hai?",
  "hi": "कृपया पुष्टि करें: डिलीवरी रद्द करके ऑर्डर विक्रेता को वापस भेज दें। सही है?",
  "ta": "உறுதிப்படுத்தவும்: டெலிவரியை ரத்து செய்து ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்பலாம். சரியா?"},
 "done_reattempt": {
  "en": "Done. Your delivery is scheduled for {day}, {slot}. Please keep your phone on.",
  "hinglish": "Ho gaya. Aapki delivery {day}, {slot} ke liye schedule hai. Phone on rakhein.",
  "hi": "हो गया। आपकी डिलीवरी {day}, {slot} के लिए तय है। कृपया फ़ोन चालू रखें।",
  "ta": "முடிந்தது. உங்கள் டெலிவரி {day}, {slot} திட்டமிடப்பட்டது. போனை ஆனில் வைக்கவும்."},
 "done_address_update": {
  "en": "Done. Your address is updated and the courier will use it for the next attempt.",
  "hinglish": "Ho gaya. Address update ho gaya, courier agli baar isi par aayega.",
  "hi": "हो गया। पता बदल दिया गया है, कूरियर अगली बार इसी पर आएगा।",
  "ta": "முடிந்தது. முகவரி மாற்றப்பட்டது, கூரியர் அடுத்த முறை இதைப் பயன்படுத்துவார்."},
 "done_prepaid": {
  "en": "Done. Your order is switched to online payment. You will receive the payment link.",
  "hinglish": "Ho gaya. Order online payment par badal gaya hai. Payment link aapko mil jayega.",
  "hi": "हो गया। ऑर्डर ऑनलाइन भुगतान पर बदल दिया गया है। भुगतान लिंक आपको मिल जाएगा।",
  "ta": "முடிந்தது. ஆர்டர் ஆன்லைன் கட்டணத்திற்கு மாற்றப்பட்டது. கட்டண இணைப்பு உங்களுக்கு வரும்."},
 "done_rto": {
  "en": "Done. The delivery is cancelled and the order will go back to the seller. Thank you.",
  "hinglish": "Ho gaya. Delivery cancel hai aur order seller ko wapas jayega. Dhanyavaad.",
  "hi": "हो गया। डिलीवरी रद्द है और ऑर्डर विक्रेता को वापस जाएगा। धन्यवाद।",
  "ta": "முடிந்தது. டெலிவரி ரத்து செய்யப்பட்டது, ஆர்டர் விற்பனையாளருக்குத் திரும்பும். நன்றி."},
 "no_offer": {
  "en": "I am not able to offer that.", "hinglish": "Yeh main offer nahi kar sakta.",
  "hi": "यह देना मेरे लिए संभव नहीं है।", "ta": "அதை என்னால் வழங்க முடியாது."},
 "no_promise": {
  "en": "I am not able to offer that. I can deliver the order again or return it to the seller. Which would you like?",
  "hinglish": "Yeh main offer nahi kar sakta. Main order dobara deliver karwa sakta hoon ya seller ko wapas bhej sakta hoon. Aap kya chahenge?",
  "hi": "यह देना मेरे लिए संभव नहीं है। ऑर्डर दोबारा डिलीवर हो सकता है या विक्रेता को वापस जा सकता है। आप क्या चाहेंगे?",
  "ta": "அதை என்னால் வழங்க முடியாது. ஆர்டரை மீண்டும் டெலிவரி செய்யலாம் அல்லது விற்பனையாளருக்குத் திருப்பி அனுப்பலாம். எது வேண்டும்?"},
 "close_politely": {
  "en": "I am sorry for the trouble. I will not take more of your time. Our support team can help you if you need anything on this order.",
  "hinglish": "Takleef ke liye maaf kijiye. Main aapka aur samay nahi lunga. Is order par madad chahiye to hamari support team aapki madad karegi.",
  "hi": "परेशानी के लिए माफ़ कीजिए। आपका और समय नहीं लेंगे। इस ऑर्डर पर मदद चाहिए तो हमारी सपोर्ट टीम आपकी मदद करेगी।",
  "ta": "சிரமத்திற்கு மன்னிக்கவும். உங்கள் நேரத்தை மேலும் எடுக்க மாட்டோம். இந்த ஆர்டருக்கு உதவி தேவைப்பட்டால் எங்கள் ஆதரவுக் குழு உதவும்."},
 "opted_out": {
  "en": "You have been opted out. We will not message you again.",
  "hinglish": "Aapko opt out kar diya gaya hai. Hum aapko dobara message nahi karenge.",
  "hi": "आपको सूची से हटा दिया गया है। हम आपको दोबारा संदेश नहीं भेजेंगे।",
  "ta": "நீங்கள் விலக்கப்பட்டீர்கள். இனி உங்களுக்குச் செய்தி அனுப்ப மாட்டோம்."},
 "redirect": {
  "en": "I can only help with your {brand} delivery.", "hinglish": "Main sirf aapki {brand} delivery mein madad kar sakta hoon.",
  "hi": "यहाँ सिर्फ़ आपकी {brand} डिलीवरी में मदद हो सकती है।", "ta": "உங்கள் {brand} டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும்."},
 "ask_change": {
  "en": "No problem. What should I change?", "hinglish": "Koi baat nahi. Kya badalna hai?",
  "hi": "कोई बात नहीं। क्या बदलना है?", "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்?"},
 "ask_keep": {
  "en": "Do you want this order delivered, or returned to the seller?",
  "hinglish": "Aapko yeh order chahiye, ya seller ko wapas bhej dein?",
  "hi": "आपको यह ऑर्डर चाहिए, या विक्रेता को वापस भेज दें?",
  "ta": "இந்த ஆர்டர் வேண்டுமா, அல்லது விற்பனையாளருக்குத் திருப்பி அனுப்பலாமா?"},
 "ask_keep_again": {
  "en": "Sorry, I need to know which one. Reply DELIVER to get the order, or RETURN to send it back to the seller.",
  "hinglish": "Maaf kijiye, dono mein se ek bataiye. Order chahiye to DELIVER likhein, seller ko wapas bhejna hai to RETURN likhein.",
  "hi": "माफ़ कीजिए, दोनों में से एक बताइए। ऑर्डर चाहिए तो DELIVER लिखें, विक्रेता को वापस भेजना है तो RETURN लिखें।",
  "ta": "மன்னிக்கவும், இரண்டில் ஒன்றைச் சொல்லவும். ஆர்டர் வேண்டும் என்றால் DELIVER, விற்பனையாளருக்குத் திருப்பி அனுப்ப RETURN என அனுப்பவும்."},
 "handoff": {
  "en": "I am passing this to our support team. They will contact you about this order.",
  "hinglish": "Main yeh hamari support team ko de raha hoon. Woh is order ke baare mein aapse sampark karenge.",
  "hi": "यह हमारी सपोर्ट टीम को दिया जा रहा है। वे इस ऑर्डर के बारे में आपसे संपर्क करेंगे।",
  "ta": "இதை எங்கள் ஆதரவுக் குழுவிடம் ஒப்படைக்கிறேன். இந்த ஆர்டர் பற்றி அவர்கள் தொடர்பு கொள்வார்கள்."},
 "already_done": {
  "en": "Your request is already recorded. Thank you.", "hinglish": "Aapki request darj ho chuki hai. Dhanyavaad.",
  "hi": "आपका अनुरोध दर्ज हो चुका है। धन्यवाद।", "ta": "உங்கள் கோரிக்கை ஏற்கனவே பதிவாகியுள்ளது. நன்றி."},
 "status_booked": {
  "en": "Your delivery is booked for {day}, {slot}. Please keep your phone on.",
  "hinglish": "Aapki delivery {day}, {slot} ke liye booked hai. Phone on rakhein.",
  "hi": "आपकी डिलीवरी {day}, {slot} के लिए तय है। कृपया फ़ोन चालू रखें।",
  "ta": "உங்கள் டெலிவரி {day}, {slot} திட்டமிடப்பட்டுள்ளது. போனை ஆனில் வைக்கவும்."},
 "not_booked": {
  "en": "A new delivery is not booked yet.", "hinglish": "Nayi delivery abhi book nahi hui hai.",
  "hi": "नई डिलीवरी अभी तय नहीं हुई है।", "ta": "புதிய டெலிவரி இன்னும் திட்டமிடப்படவில்லை."},
 "status_rto": {
  "en": "This order is going back to the seller, so it will not be delivered.",
  "hinglish": "Yeh order seller ko wapas ja raha hai, isliye deliver nahi hoga.",
  "hi": "यह ऑर्डर विक्रेता को वापस जा रहा है, इसलिए डिलीवर नहीं होगा।",
  "ta": "இந்த ஆர்டர் விற்பனையாளருக்குத் திரும்புகிறது, எனவே டெலிவரி செய்யப்படாது."},
 "support": {
  "en": "You can also reach support at {contact}.", "hinglish": "Aap support se yahan bhi baat kar sakte hain: {contact}.",
  "hi": "आप सपोर्ट से यहाँ भी संपर्क कर सकते हैं: {contact}", "ta": "ஆதரவுக் குழுவை இங்கும் தொடர்பு கொள்ளலாம்: {contact}"},
 "warm": {"en": "Have a lovely day!", "hinglish": "Aapka din shubh ho!", "hi": "आपका दिन शुभ हो!", "ta": "இனிய நாள்!"},
 "reminder": {
  "en": "Reminder: your {brand} order is waiting for your reply so we can deliver it.",
  "hinglish": "Reminder: aapka {brand} order delivery ke liye aapke jawab ka intezaar kar raha hai.",
  "hi": "याद दिला दें: आपका {brand} ऑर्डर डिलीवरी के लिए आपके जवाब का इंतज़ार कर रहा है।",
  "ta": "நினைவூட்டல்: உங்கள் {brand} ஆர்டர் டெலிவரிக்கு உங்கள் பதிலுக்காகக் காத்திருக்கிறது."},
}
SLOT = {
 "morning": {"en": "morning", "hinglish": "subah", "hi": "सुबह", "ta": "காலை"},
 "afternoon": {"en": "afternoon", "hinglish": "dopahar", "hi": "दोपहर", "ta": "மதியம்"},
 "evening": {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"},
}

OR = {"en": "or", "hinglish": "ya", "hi": "या", "ta": "அல்லது"}


def options(slots: list[str], lang: str) -> str:
    names = [SLOT[x][lang] for x in slots]
    return f"{', '.join(names[:-1])} {OR[lang]} {names[-1]}"


def fmt(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def say(key: str, lang: str, **values) -> str:
    return T[key][lang].format(**values)
