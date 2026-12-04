"""Build data/eval/complaint_train.csv: labelled complaint texts for fine-tuning the Role 3 text model.

Run:  python scripts/make_training_texts.py

Honest notes (also written into every row's `note` column):
- The texts are AI-generated, not written by citizens. They are for TRAINING only.
- data/eval/teammate_blind.csv (30 texts) is the TEST set: none of its sentences may appear here (checked below).
- Labels: no_water, low_pressure, vague, waterlogging, other (non-water complaints and traps such as gas, power, bills).
Every core sentence is combined with a place / time wrapper at random so the model does not learn place names.
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "eval" / "complaint_train.csv"
SEED = 13

CORES: dict[tuple[str, str], list[str]] = {
    # ---------------------------------------------------------------- Bangla script
    ("bn", "no_water"): [
        "আজ সকাল থেকে কল দিয়ে পানি পড়ছে না", "পানির লাইন একদম শুকনো হয়ে আছে", "তিন দিন ধরে বাসায় পানির সরবরাহ বন্ধ",
        "কলটা খুললে শুধু বাতাস বের হয়", "ওয়াসার পানি আজ আসেইনি", "পানি নেই, সকালে গোসলও করতে পারিনি",
        "সারাদিন লাইনে পানি দেয়নি", "রাতে পানি আসার কথা ছিল, আসেনি", "বাড়ির সব কল শুকিয়ে গেছে",
        "পানি সরবরাহ পুরোপুরি বন্ধ হয়ে গেছে", "মোটর চালিয়েও পানি উঠছে না, লাইনে পানিই নেই", "দুদিন হলো পানি পাচ্ছি না"],
    ("bn", "low_pressure"): [
        "কলে পানি খুব আস্তে আস্তে আসছে", "দোতলায় পানি পৌঁছাচ্ছে না, চাপ কম", "পানির প্রেশার আজকাল অনেক কমে গেছে",
        "লাইনে পানি আছে কিন্তু জোর নেই", "কল খুললে ফোঁটা ফোঁটা করে পড়ে", "ছাদের ট্যাংকে পানি উঠতে অনেক সময় লাগে",
        "পানির গতি খুব ধীর, কাজ চলছে না", "চাপ এতটাই কম যে ওপরের তলায় পানি যায় না", "সন্ধ্যার পর পানির চাপ নেমে যায়",
        "বাথরুমের কলে পানির জোর একদম কম", "পাম্প ছাড়া পানি ওপরে ওঠে না", "পানি আসে ঠিকই, কিন্তু খুবই দুর্বল"],
    ("bn", "vague"): [
        "পানি নিয়ে সমস্যা হচ্ছে, একটু দেখুন", "আমাদের পাড়ায় পানির ব্যাপারে কিছু একটা গোলমাল",
        "ওয়াসা কিছু করছে না, পানির সমস্যা কবে মিটবে?", "পানির পরিস্থিতি সুবিধার না", "পানির বিষয়ে একটা অভিযোগ আছে",
        "এলাকার পানি নিয়ে সবাই বিরক্ত", "দয়া করে পানির সমস্যাটা দেখুন", "পানির জন্য খুব ভুগছি",
        "পানি সরবরাহে অনিয়ম চলছে", "পানি নিয়ে আবার সেই পুরনো সমস্যা", "কেউ কি পানির ব্যাপারটা দেখবেন?",
        "পানির সংযোগে কিছু একটা ঠিক নেই"],
    ("bn", "waterlogging"): [
        "বৃষ্টির পানি জমে রাস্তা ডুবে গেছে", "ড্রেন আটকে গিয়ে পানি নামছে না", "জলাবদ্ধতায় বাসার নিচতলায় পানি ঢুকেছে",
        "রাস্তায় কোমর পানি, গাড়ি চলছে না", "নর্দমার পানি উপচে বাড়ির সামনে জমেছে", "বর্ষায় প্রতিবার এই গলিতে পানি জমে থাকে",
        "সুয়ারেজ লাইন ফেটে নোংরা পানি ছড়াচ্ছে", "জমে থাকা পানিতে মশা বাড়ছে", "ভারী বৃষ্টির পর স্কুলের মাঠে পানি জমে আছে",
        "ম্যানহোল দিয়ে নোংরা পানি বের হচ্ছে", "রাস্তার পানি নামছে না, ড্রেন পরিষ্কার করুন", "জলাবদ্ধতা দূর করার ব্যবস্থা নিন"],
    ("bn", "other"): [
        "বিদ্যুৎ নেই সকাল থেকে, ফ্যান বন্ধ", "গ্যাসের লাইনে সমস্যা, চুলা জ্বলছে না", "ইন্টারনেট কাজ করছে না দুই দিন",
        "রাস্তার বাতি জ্বলছে না, অন্ধকার", "ময়লার গাড়ি আসেনি তিন দিন", "বিল অনেক বেশি এসেছে, ঠিক করে দিন",
        "রাস্তায় বড় গর্ত, দুর্ঘটনা হতে পারে", "বাসার লিফট নষ্ট", "মোবাইল নেটওয়ার্ক পাচ্ছি না",
        "প্রতিবেশীর গানের শব্দে ঘুমানো যাচ্ছে না", "ট্রাফিক সিগন্যাল বন্ধ হয়ে আছে", "পানির বিল ভুল এসেছে, মিটার দেখুন"],
    # ---------------------------------------------------------------- Banglish (Bangla in English letters)
    ("banglish", "no_water"): [
        "aj shokal theke kole pani ashche na", "line ekdom shukiye gese, pani nai", "tin din dhore bashay pani pai na",
        "tap khulle shudhu batas ber hoy", "WASA r pani aj ashenai", "raat e pani ashar kotha chilo, ashe nai",
        "shob kol shukno, pani shesh", "pani shorboraho purapuri bondho", "motor chaliyeo pani uthche na, line e pani e nai",
        "dui din holo pani peyechi na", "gosholkhana e pani nai, ki korbo", "area te kal rat theke pani nai"],
    ("banglish", "low_pressure"): [
        "kole pani khub aste aste ashche", "dotolay pani pouchache na, pressure kom", "pani r pressure ager cheye onek kome geche",
        "line e pani ache kintu jor nai", "tap e phota phota kore pani pore", "chader tank e pani uthte onek somoy lage",
        "pani r speed khub slow", "pressure eto kom je upor tola e pani jay na", "shondhyar por pani r pressure neme jay",
        "bathroom er kole pani r jor ekdom kom", "pump chara pani upore uthe na", "pani ashe thikই kintu khub durbol".replace("ই", "i")],
    ("banglish", "vague"): [
        "pani niye shomossha hocche, ektu dekhen", "amader para te pani r byapare golmal",
        "WASA kichu korche na, pani r shomossha kobe mitbe?", "pani r poristhiti shubidhar na", "pani r bishoye ekta obhijog ache",
        "elakar pani niye shobai birokto", "doya kore pani r shomossha ta dekhen", "pani r jonno khub bhugchi",
        "pani shorboraho te onoyom cholche", "pani niye abar shei purono shomossha", "keu ki pani r byaparta dekhben?",
        "pani r connection e kichu ekta thik nai"],
    ("banglish", "waterlogging"): [
        "brishti r pani jome rasta dube geche", "drain atke gie pani namche na", "jolabodhdhotay bashar nichtolay pani dhukeche",
        "rastay komor pani, gari chole na", "nordomar pani uchle bari r samne jomeche", "borshay protibar ei golite pani jome thake",
        "sewer line fete nongra pani chhorache", "jome thaka pani te mosha bartche", "bhari brishtir por school er math e pani jomeche",
        "manhole diye nongra pani ber hocche", "rastar pani namche na, drain porishkar korun", "jolabodhdhota dur korar bebostha nin"],
    ("banglish", "other"): [
        "shokal theke current nai, fan bondho", "gas line e shomossha, chula jolche na", "internet kaj korche na dui din",
        "rastar batti jolche na, andhokar", "moylar gari ashe ni tin din", "bill onek beshi eshechhe, thik kore din",
        "rastay boro gorto, durghotona hote pare", "bashar lift nosto", "mobile network pachhi na",
        "protibeshir gaan er shobde ghumano jachhe na", "traffic signal bondho hoye ache", "pani r bill vul eshechhe, meter dekhen"],
    # ---------------------------------------------------------------- English
    ("en", "no_water"): [
        "No water coming from the taps since this morning", "The water line is completely dry",
        "Three days without any water supply at our house", "Only air comes out when I open the tap",
        "WASA water did not come today at all", "We were supposed to get water at night, nothing came",
        "Every tap in the house has run dry", "Water supply has been cut off entirely",
        "Even with the pump running there is no water in the line", "We haven't had water for two days",
        "Can't even take a bath, there is no water", "No water in our lane since last night"],
    ("en", "low_pressure"): [
        "Water is coming out very slowly from the tap", "Water is not reaching the second floor, pressure is low",
        "Water pressure has dropped a lot lately", "There is water in the line but no force",
        "The tap only drips, drop by drop", "Rooftop tank takes ages to fill", "Flow is so slow that we can't do any work",
        "Pressure is so low that upper floors get nothing", "Pressure falls after evening every day",
        "Bathroom tap has hardly any force", "Water does not climb up without a pump", "Water comes but it is very feeble"],
    ("en", "vague"): [
        "There is some problem with water, please look into it", "Our locality has a water trouble, kindly attend",
        "WASA is doing nothing about the water trouble", "Water situation here is not good", "I have a complaint about water",
        "Everyone in the area is fed up with the water", "Kindly check the water issue", "We are suffering a lot because of water",
        "Irregularities in the water service continue", "The same old water problem again",
        "Will someone look into the water matter?", "The water connection is not right somehow"],
    ("en", "waterlogging"): [
        "Rain water has collected and the road is submerged", "Blocked drain is flooding the street",
        "Waterlogging has entered the ground floor of our building", "Waist deep water on the road, vehicles can't pass",
        "Drain water overflowed in front of the house", "Every monsoon this lane gets waterlogged",
        "Sewage line burst and dirty water is spreading", "Stagnant water is breeding mosquitoes",
        "The school field is under water after heavy rain", "Dirty water is coming out of the manhole",
        "Road water is not draining, please clean the drain", "Please fix the waterlogging problem"],
    ("en", "other"): [
        "No electricity since morning, fans are off", "Gas line problem, stove is not lighting", "Internet has been down for two days",
        "Street light is not working, it's dark", "Garbage truck hasn't come for three days",
        "My bill is much higher than usual, please fix it", "Huge pothole on the road, risk of accidents",
        "The elevator in our building is broken", "No mobile network in this area", "Neighbour's loud music is not letting us sleep",
        "Traffic signal is out of order", "Water bill is wrong, please check the meter"],
}

WRAP = {
    "bn": ["মোহাম্মদপুরে ", "ধানমন্ডি ২৭-এ ", "মিরপুর ১০ নম্বরে ", "আমাদের এলাকায় ", "গতকাল থেকে ", "আজ ভোর থেকে ", "শ্যামলীতে ", "জুরাইনে "],
    "banglish": ["Mohammadpur e ", "Dhanmondi 27 e ", "Mirpur 10 e ", "amader elakay ", "gotokal theke ", "aj bhor theke ", "Shyamoli te ", "Jurain e "],
    "en": ["In Mohammadpur, ", "Dhanmondi 27: ", "Mirpur 10 - ", "In our area, ", "Since yesterday, ", "Since early today, ", "Shyamoli: ", "Jurain, "],
}


def build() -> list[dict]:
    rng = random.Random(SEED)
    rows, seen = [], set()
    for (lang, label), cores in CORES.items():
        for core in cores:
            variants = [core, rng.choice(WRAP[lang]) + core]
            for text in variants:
                if text not in seen:
                    seen.add(text)
                    rows.append({"text": text, "language": lang, "label": label, "note": "AI-generated synthetic text for training"})
    rng.shuffle(rows)
    return rows


def main() -> None:
    rows = build()
    blind = {r["text"].strip() for r in csv.DictReader(open(ROOT / "data" / "eval" / "teammate_blind.csv", encoding="utf-8-sig"))}
    clash = [r["text"] for r in rows if r["text"] in blind]
    assert not clash, f"training texts must not appear in the blind test set: {clash}"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["text", "language", "label", "note"])
        w.writeheader()
        w.writerows(rows)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["label"]] = counts.get(r["label"], 0) + 1
    print(f"wrote {len(rows)} texts to {OUT.relative_to(ROOT)}  by label: {counts}")


if __name__ == "__main__":
    main()
