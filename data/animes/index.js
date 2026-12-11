/* ============================================================================
 * 动漫索引 —— 加新动漫就两件事：
 *   1) 在 data/animes/ 下新建一个 xxx.js 文件（复制 esper-mami.js 改内容）
 *   2) 在下面的列表里加一行 "xxx.js"
 * 页面会自动加载并显示，无需改其它文件。
 * ==========================================================================*/

window.__ANIME_FILES__ = [
  "arcane-s1.js",
  "arcane-s2.js",
  "aya-and-the-witch-2021.js",
  "esper-mami.js",
  "from-up-on-poppy-hill-2011.js",
  "ghiblies-episode-2-2002.js",
  "grave-of-the-fireflies-1988.js",
  "hisaishi-in-budoukan-2008.js",
  "howls-moving-castle-2004.js",
  "kikis-delivery-service-1989.js",
  "laputa-castle-in-the-sky-1986.js",
  "lupin-the-castle-of-cagliostro-1979.js",
  "my-neighbor-totoro-1988.js",
  "my-neighbors-the-yamadas-1999.js",
  "nausicaa-1984.js",
  "ocean-waves-1993.js",
  "on-your-mark-1995.js",
  "only-yesterday-1991.js",
  "ponyo-on-the-cliff-2008.js",
  "porco-rosso-1992.js",
  "princess-mononoke-1997.js",
  "spirited-away-2001.js",
  "tales-from-earthsea-2006.js",
  "the-borrower-arrietty-2010.js",
  "the-boy-and-the-heron-2023.js",
  "the-cat-returns-2002.js",
  "the-kingdom-of-dreams-and-madness-2013.js",
  "the-racoon-war-1994.js",
  "the-red-turtle-2016.js",
  "the-tale-of-princess-kaguya-2013.js",
  "the-wind-rises-2013.js",
  "when-marnie-was-there-2014.js",
  "whisper-of-the-heart-1995.js",
];


/* 注册函数：每个动漫文件里调用 registerAnime({...}) */
window.__ANIMES__ = window.__ANIMES__ || [];
window.registerAnime = function (anime) {
  if (anime && anime.id) window.__ANIMES__.push(anime);
};

/* 动态加载索引里列出的所有动漫文件，全部加载完后触发 animeReady 事件 */
(function () {
  const base = document.currentScript?.src?.replace(/index\.js.*$/, "") || "data/animes/";
  const files = window.__ANIME_FILES__;

  let pending = files.length;
  const done = () => {
    if (--pending <= 0) {
      window.__ANIMES_READY__ = true;
      window.dispatchEvent(new Event("animeReady"));
    }
  };

  if (!files.length) {
    window.__ANIMES_READY__ = true;
    setTimeout(() => window.dispatchEvent(new Event("animeReady")), 0);
    return;
  }

  for (const f of files) {
    const s = document.createElement("script");
    s.src = base + f;
    s.async = false;
    s.onload = done;
    s.onerror = done; // 单个失败也继续
    document.head.appendChild(s);
  }
})();
