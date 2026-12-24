#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据 _transcoded/manifest.json 生成 data/animes/*.js 并更新 index.js"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAN = ROOT / "_transcoded" / "manifest.json"
OUT = ROOT / "data" / "animes"

# slug -> (genres, rating, summary)
EXTRA = {
    "laputa-castle-in-the-sky-1986": (["奇幻", "冒险", "科幻"], 9.2,
        "少女希达与少年巴鲁为守护飞行石与天空之城拉普达，展开一段横越云海的冒险。宫崎骏早期集大成之作。"),
    "only-yesterday-1991": (["日常", "剧情", "青春"], 8.6,
        "27 岁的妙子请假回乡，在记忆与现实交错中重新审视自己的童年与人生选择。高畑勋细腻写实的代表作。"),
    "nausicaa-1984": (["奇幻", "冒险", "科幻"], 8.9,
        "腐海蔓延、诸国征战的时代，风之谷公主娜乌西卡以理解与共情，寻找人与自然的共存之路。"),
    "hisaishi-in-budoukan-2008": (["音乐", "纪录"], 9.4,
        "久石让 in 武道馆：宫崎骏动画音乐全记录现场演奏会，2008 年于日本武道馆举办，三日连演。"),
    "whisper-of-the-heart-1995": (["日常", "青春", "恋爱"], 8.8,
        "爱读书的少女月岛雫与立志成为小提琴工匠的少年圣司相遇，在迷茫中寻找各自的道路。"),
    "kikis-delivery-service-1989": (["奇幻", "日常", "成长"], 8.7,
        "13 岁的见习魔女琪琪带着黑猫吉吉来到海边小镇独立生活，在快递工作中学会面对挫折与成长。"),
    "princess-mononoke-1997": (["奇幻", "冒险", "史诗"], 9.3,
        "被诅咒的少年阿席达卡踏入人类与森林诸神之争，在魔法公主珊与铁工场之间寻找共存的可能。"),
    "the-racoon-war-1994": (["喜剧", "奇幻", "日常"], 8.5,
        "东京多摩丘陵的狸猫们为保卫家园，以变身术与人类展开一场充满幽默的保卫战。高畑勋执导。"),
    "spirited-away-2001": (["奇幻", "冒险", "成长"], 9.4,
        "少女千寻误入神灵世界，父母化为猪，她在汤屋工作求生，最终找回名字与勇气。奥斯卡最佳动画长片。"),
    "howls-moving-castle-2004": (["奇幻", "冒险", "恋爱"], 9.1,
        "被诅咒变成老人的苏菲走进移动城堡，与魔法师哈尔一同卷入战争与诅咒的漩涡。"),
    "porco-rosso-1992": (["冒险", "剧情", "航空"], 8.9,
        "一战后的亚得里亚海，猪脸的赏金飞行员波鲁克驾驶红色水上飞机，在空战与旧情之间游走。"),
    "my-neighbor-totoro-1988": (["奇幻", "日常", "家庭"], 9.2,
        "搬到乡下的姐妹小月与小梅遇见了森林精灵龙猫，一段温暖治愈的童年奇遇。"),
    "the-kingdom-of-dreams-and-madness-2013": (["纪录", "传记"], 8.7,
        "纪录片：跟随宫崎骏与高畑勋，记录《起风了》制作期间吉卜力工作室的日常与坚持。"),
    "ponyo-on-the-cliff-2008": (["奇幻", "家庭", "冒险"], 8.6,
        "悬崖上的金鱼公主波妞与五岁男孩宗介相遇，为了变成人类而掀起一场海啸。"),
    "grave-of-the-fireflies-1988": (["剧情", "战争", "历史"], 9.2,
        "二战末期，清太与妹妹节子在战火中相依为命，一段关于生存与失去的沉重物语。"),
    "the-red-turtle-2016": (["奇幻", "剧情", "默剧"], 8.4,
        "男子漂流荒岛，屡次被巨龟阻止离岛，最终与自然、与生命循环达成和解。无对白的诗意之作。"),
    "ocean-waves-1993": (["青春", "剧情", "校园"], 8.3,
        "高中生的三角友情与初恋，在海风与考试季中悄然生长。吉卜力少见的学生题材作品。"),
    "the-tale-of-princess-kaguya-2013": (["奇幻", "剧情", "历史"], 9.0,
        "竹中诞生的辉耀姬向往人间自由，却被迫返回月宫。水墨画风的东方古典悲歌。"),
    "the-wind-rises-2013": (["剧情", "历史", "传记"], 8.8,
        "零式战机设计者堀越二郎的青春与爱情，在动荡年代里追逐飞翔之梦。"),
    "tales-from-earthsea-2006": (["奇幻", "冒险", "剧情"], 7.6,
        "王子亚刃弑父后逃亡，与法师雀鹰一同追寻世界失衡的根源。宫崎吾朗执导。"),
    "lupin-the-castle-of-cagliostro-1979": (["冒险", "喜剧", "动作"], 8.9,
        "鲁邦三世潜入卡里奥斯特罗公国，救出被囚的公主克拉丽丝。宫崎骏执导的系列经典。"),
    "my-neighbors-the-yamadas-1999": (["日常", "喜剧", "家庭"], 8.4,
        "山田一家五口的琐碎日常，以四格漫画般的笔触描绘平凡生活中的小确幸。"),
    "the-cat-returns-2002": (["奇幻", "日常", "冒险"], 8.2,
        "少女小春救下猫王子，被邀请到猫王国做新娘，在奇幻世界里重新认识自己。"),
    "from-up-on-poppy-hill-2011": (["青春", "剧情", "恋爱"], 8.5,
        "1963 年的横滨，高中生海与俊因校刊结缘，在战后重建与身世之谜中萌生初恋。"),
    "the-borrower-arrietty-2010": (["奇幻", "日常", "冒险"], 8.6,
        "身高十厘米的借物少女艾莉缇与人类男孩翔相遇，在小小世界里守护彼此的温柔。"),
    "when-marnie-was-there-2014": (["剧情", "悬疑", "青春"], 8.5,
        "内向少女杏奈在北海道海边小镇遇见神秘少女玛妮，揭开一段跨越时光的往事。"),
    "on-your-mark-1995": (["短片", "音乐", "科幻"], 7.7,
        "宫崎骏为 CHAGE and ASKA 同名歌曲执导的 6 分 46 秒动画短片。两名特警救出被囚禁的天使少女，一段关于守护与自由的幻想。"),
    "ghiblies-episode-2-2002": (["短片", "喜剧", "日常"], 7.4,
        "百濑义行执导的吉卜力短片集第二弹，以独特的速写笔触描绘工作室日常与幻想小品，全长约 24 分钟。"),
}

TEMPLATE = '''/* {title} —— {titleEn} ({year})
 * 封面按约定自动读取：assets/cover/{slug}.jpg（没有就回退占位图）*/
registerAnime({{
  "id": "{slug}",
  "title": {title_json},
  "titleRomaji": {title_en_json},
  "year": {year},
  "genres": {genres_json},
  "status": "已完结",
  "rating": {rating},
  "studio": "吉卜力工作室",
  "summary": {summary_json},
  "release": {{
    "tag": "ghibli",
    "file": "{slug}.mp4"
  }},
  "episodeCount": 1,
  "episodeTitles": {{ "1": {title_json} }}
}});
'''


def js(s):
    return json.dumps(s, ensure_ascii=False)


def main():
    man = json.loads(MAN.read_text(encoding="utf-8"))
    files = []
    for m in man:
        slug = m["slug"]
        genres, rating, summary = EXTRA[slug]
        code = TEMPLATE.format(
            title=m["title"], titleEn=m["titleEn"], year=m["year"], slug=slug,
            title_json=js(m["title"]), title_en_json=js(m["titleEn"]),
            genres_json=json.dumps(genres, ensure_ascii=False),
            rating=rating, summary_json=js(summary),
        )
        (OUT / f"{slug}.js").write_text(code, encoding="utf-8")
        files.append(f"{slug}.js")
        print(f"[OK] {slug}.js")

    # 更新 index.js 的文件列表，保留 esper-mami
    idx = OUT / "index.js"
    txt = idx.read_text(encoding="utf-8")
    all_files = ["esper-mami.js"] + sorted(files)
    block = "window.__ANIME_FILES__ = [\n" + "".join(f'  "{f}",\n' for f in all_files) + "];"
    import re
    txt = re.sub(r"window\.__ANIME_FILES__ = \[.*?\];", block, txt, flags=re.S)
    idx.write_text(txt, encoding="utf-8")
    print(f"\nindex.js 已更新，共 {len(all_files)} 部")


if __name__ == "__main__":
    main()
