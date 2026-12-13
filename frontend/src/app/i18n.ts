import type { Lang } from '../types';

type T = Record<Lang, string>;
/** ASHA-facing labels in 5 languages. ANM and administrator screens are English-first. */
export const W = {
  today: { en: 'Today', hi: 'आज', kn: 'ಇಂದು', mr: 'आज', te: 'ఈరోజు' },
  record: { en: 'Record visit', hi: 'विज़िट दर्ज करें', kn: 'ಭೇಟಿ ದಾಖಲಿಸಿ', mr: 'भेट नोंदवा', te: 'సందర్శన నమోదు' },
  people: { en: 'Families', hi: 'परिवार', kn: 'ಕುಟುಂಬಗಳು', mr: 'कुटुंबे', te: 'కుటుంబాలు' },
  referrals: { en: 'Referrals', hi: 'रेफ़रल', kn: 'ರೆಫರಲ್', mr: 'रेफरल', te: 'రెఫరల్స్' },
  map: { en: 'Map', hi: 'नक्शा', kn: 'ನಕ್ಷೆ', mr: 'नकाशा', te: 'మ్యాప్' },
  guide: { en: 'Health guide', hi: 'स्वास्थ्य गाइड', kn: 'ಆರೋಗ್ಯ ಮಾರ್ಗದರ್ಶಿ', mr: 'आरोग्य मार्गदर्शक', te: 'ఆరోగ్య గైడ్' },
  vaani: { en: 'Ask Vaani', hi: 'वाणी से पूछें', kn: 'ವಾಣಿಯನ್ನು ಕೇಳಿ', mr: 'वाणीला विचारा', te: 'వాణిని అడగండి' },
  settings: { en: 'Settings', hi: 'सेटिंग', kn: 'ಸೆಟ್ಟಿಂಗ್', mr: 'सेटिंग्ज', te: 'సెట్టింగ్‌లు' },
  reports: { en: 'Reports', hi: 'रिपोर्ट', kn: 'ವರದಿಗಳು', mr: 'अहवाल', te: 'నివేదికలు' },
  due: { en: 'Due today and overdue', hi: 'आज और बकाया काम', kn: 'ಇಂದು ಮತ್ತು ಬಾಕಿ', mr: 'आज आणि थकीत', te: 'ఈరోజు మరియు బాకీ' },
  nothing_due: { en: 'Nothing due today.', hi: 'आज कुछ बाकी नहीं।', kn: 'ಇಂದು ಏನೂ ಬಾಕಿ ಇಲ್ಲ.', mr: 'आज काही बाकी नाही.', te: 'ఈరోజు ఏమీ బాకీ లేదు.' },
  messages: { en: 'Messages', hi: 'संदेश', kn: 'ಸಂದೇಶಗಳು', mr: 'संदेश', te: 'సందేశాలు' },
  no_messages: { en: 'No new messages.', hi: 'कोई नया संदेश नहीं।', kn: 'ಹೊಸ ಸಂದೇಶಗಳಿಲ್ಲ.', mr: 'नवीन संदेश नाहीत.', te: 'కొత్త సందేశాలు లేవు.' },
  overdue: { en: 'overdue', hi: 'बकाया', kn: 'ಬಾಕಿ', mr: 'थकीत', te: 'బాకీ' },
  choose_person: { en: 'Who did you visit?', hi: 'किससे मिलीं?', kn: 'ಯಾರನ್ನು ಭೇಟಿ ಮಾಡಿದಿರಿ?', mr: 'कोणाला भेटलात?', te: 'ఎవరిని కలిశారు?' },
  search: { en: 'Search by name', hi: 'नाम से खोजें', kn: 'ಹೆಸರಿನಿಂದ ಹುಡುಕಿ', mr: 'नावाने शोधा', te: 'పేరుతో వెతకండి' },
  speak: { en: 'Tap and speak', hi: 'टैप करें और बोलें', kn: 'ಒತ್ತಿ ಮಾತನಾಡಿ', mr: 'दाबा आणि बोला', te: 'నొక్కి మాట్లాడండి' },
  stop: { en: 'Stop', hi: 'रोकें', kn: 'ನಿಲ್ಲಿಸಿ', mr: 'थांबवा', te: 'ఆపండి' },
  listening: { en: 'Listening… speak now', hi: 'सुन रही हूँ… अब बोलिए', kn: 'ಕೇಳುತ್ತಿದ್ದೇನೆ… ಈಗ ಮಾತನಾಡಿ', mr: 'ऐकत आहे… आता बोला', te: 'వింటున్నాను… ఇప్పుడు మాట్లాడండి' },
  transcribing: { en: 'Converting speech to text…', hi: 'आवाज़ को लिखा जा रहा है…', kn: 'ಮಾತನ್ನು ಪಠ್ಯಕ್ಕೆ ಬದಲಾಯಿಸಲಾಗುತ್ತಿದೆ…', mr: 'आवाजाचे लेखन होत आहे…', te: 'మాటను పాఠ్యంగా మారుస్తోంది…' },
  type_here: { en: 'Or type here — keyboard voice typing and Wispr Flow dictation also work in this box', hi: 'या यहाँ लिखें — कीबोर्ड वॉइस टाइपिंग या Wispr Flow भी इस खाने में चलेंगे', kn: 'ಅಥವಾ ಇಲ್ಲಿ ಬರೆಯಿರಿ — ಕೀಬೋರ್ಡ್ ಧ್ವನಿ ಟೈಪಿಂಗ್ ಅಥವಾ Wispr Flow ಸಹ ಇಲ್ಲಿ ಕೆಲಸ ಮಾಡುತ್ತವೆ', mr: 'किंवा इथे लिहा — कीबोर्ड व्हॉइस टायपिंग किंवा Wispr Flow सुद्धा इथे चालते', te: 'లేదా ఇక్కడ టైప్ చేయండి — కీబోర్డ్ వాయిస్ టైపింగ్ లేదా Wispr Flow కూడా ఇక్కడ పనిచేస్తాయి' },
  understand: { en: 'Fill the form from this', hi: 'इससे फ़ॉर्म भरें', kn: 'ಇದರಿಂದ ಫಾರ್ಮ್ ತುಂಬಿ', mr: 'यातून फॉर्म भरा', te: 'దీని నుండి ఫారం నింపండి' },
  check: { en: 'Check before saving', hi: 'सेव करने से पहले जाँचें', kn: 'ಉಳಿಸುವ ಮೊದಲು ಪರಿಶೀಲಿಸಿ', mr: 'जतन करण्यापूर्वी तपासा', te: 'సేవ్ చేసే ముందు తనిఖీ చేయండి' },
  confirm_save: { en: 'I checked this with the person. Save the visit.', hi: 'मैंने व्यक्ति के साथ जाँच लिया है। विज़िट सेव करें।', kn: 'ನಾನು ವ್ಯಕ್ತಿಯೊಂದಿಗೆ ಪರಿಶೀಲಿಸಿದ್ದೇನೆ. ಭೇಟಿ ಉಳಿಸಿ.', mr: 'मी व्यक्तीसोबत तपासले आहे. भेट जतन करा.', te: 'నేను వ్యక్తితో తనిఖీ చేశాను. సందర్శన సేవ్ చేయండి.' },
  save: { en: 'Save visit', hi: 'विज़िट सेव करें', kn: 'ಭೇಟಿ ಉಳಿಸಿ', mr: 'भेट जतन करा', te: 'సందర్శన సేవ్ చేయండి' },
  saved_server: { en: 'Saved on the server.', hi: 'सर्वर पर सेव हो गया।', kn: 'ಸರ್ವರ್‌ನಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ.', mr: 'सर्व्हरवर जतन झाले.', te: 'సర్వర్‌లో సేవ్ అయింది.' },
  saved_queue: { en: 'Saved on this phone. It will be sent when the internet is back.', hi: 'फ़ोन में सेव है। इंटरनेट आने पर भेजा जाएगा।', kn: 'ಫೋನ್‌ನಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ. ಇಂಟರ್ನೆಟ್ ಬಂದಾಗ ಕಳುಹಿಸಲಾಗುತ್ತದೆ.', mr: 'फोनवर जतन आहे. इंटरनेट आल्यावर पाठवले जाईल.', te: 'ఫోన్‌లో సేవ్ అయింది. ఇంటర్నెట్ వచ్చినప్పుడు పంపబడుతుంది.' },
  refer_now: { en: 'Prepare referral', hi: 'रेफ़रल तैयार करें', kn: 'ರೆಫರಲ್ ಸಿದ್ಧಪಡಿಸಿ', mr: 'रेफरल तयार करा', te: 'రెఫరల్ సిద్ధం చేయండి' },
  why_alert: { en: 'Why this alert', hi: 'यह चेतावनी क्यों', kn: 'ಈ ಎಚ್ಚರಿಕೆ ಏಕೆ', mr: 'ही सूचना का', te: 'ఈ హెచ్చరిక ఎందుకు' },
  add_family: { en: 'Register a family member', hi: 'परिवार का सदस्य जोड़ें', kn: 'ಕುಟುಂಬ ಸದಸ್ಯರನ್ನು ಸೇರಿಸಿ', mr: 'कुटुंब सदस्य जोडा', te: 'కుటుంబ సభ్యుడిని నమోదు చేయండి' },
  save_location: { en: 'Save this house location (GPS)', hi: 'इस घर की लोकेशन सेव करें (GPS)', kn: 'ಈ ಮನೆಯ ಸ್ಥಳ ಉಳಿಸಿ (GPS)', mr: 'या घराचे ठिकाण जतन करा (GPS)', te: 'ఈ ఇంటి స్థానాన్ని సేవ్ చేయండి (GPS)' },
  offline_note: { en: 'Offline: showing the copy saved on this phone.', hi: 'ऑफ़लाइन: फ़ोन में सेव कॉपी दिख रही है।', kn: 'ಆಫ್‌ಲೈನ್: ಫೋನ್‌ನಲ್ಲಿ ಉಳಿಸಿದ ಪ್ರತಿ.', mr: 'ऑफलाइन: फोनवर जतन केलेली प्रत.', te: 'ఆఫ్‌లైన్: ఫోన్‌లో సేవ్ చేసిన కాపీ.' },
  ask: { en: 'Ask a health question', hi: 'स्वास्थ्य सवाल पूछें', kn: 'ಆರೋಗ್ಯ ಪ್ರಶ್ನೆ ಕೇಳಿ', mr: 'आरोग्य प्रश्न विचारा', te: 'ఆరోగ్య ప్రశ్న అడగండి' },
  send: { en: 'Send', hi: 'भेजें', kn: 'ಕಳುಹಿಸಿ', mr: 'पाठवा', te: 'పంపండి' },
  cancel: { en: 'Cancel', hi: 'रद्द करें', kn: 'ರದ್ದುಮಾಡಿ', mr: 'रद्द करा', te: 'రద్దు' },
  sign_out: { en: 'Sign out', hi: 'साइन आउट', kn: 'ಸೈನ್ ಔಟ್', mr: 'साइन आउट', te: 'సైన్ అవుట్' },
} satisfies Record<string, T>;

export function L(lang: Lang, k: keyof typeof W): string {
  return W[k][lang] ?? W[k].en;
}

export const LANGS: { id: Lang; label: string }[] = [
  { id: 'hi', label: 'हिन्दी' },
  { id: 'kn', label: 'ಕನ್ನಡ' },
  { id: 'te', label: 'తెలుగు' },
  { id: 'mr', label: 'मराठी' },
  { id: 'en', label: 'English' },
];

export const STATUS_LABEL: Record<string, string> = {
  created: 'Draft',
  sent: 'Sent',
  acknowledged: 'Acknowledged',
  under_review: 'Under review',
  follow_up_assigned: 'Follow-up assigned',
  resolved: 'Resolved',
  cancelled: 'Cancelled',
};
