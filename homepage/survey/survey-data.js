// サイト一覧の設問（/survey）。全サイトのまとめの上に出す。形は survey.js の先頭。文は [日本語, 한국어, English, 繁體中文]。
window.SURVEY = {
  key: "/",
  title: ["ふだんの使い方", "평소 사용 방식", "How you spend your time here", "平常的使用方式"],
  groups: [{ id: "use", name: ["過ごし方", "보내는 방식", "How you spend it", "度過時間的方式"] }],
  axes: [
    { id: "read", group: "use", name: ["読んで知る", "읽고 알기", "Reading up", "閱讀吸收"] },
    { id: "learn", group: "use", name: ["手を動かして覚える", "직접 해 보며 익히기", "Learning by doing", "動手學習"] },
    { id: "play", group: "use", name: ["遊んで上達する", "놀면서 실력 늘리기", "Playing and improving", "邊玩邊進步"] },
    { id: "make", group: "use", name: ["作って残す", "만들어 남기기", "Making and keeping", "製作與保存"] },
  ],
  questions: [
    {
      id: "free",
      text: ["30 分だけ空きました。何をしますか", "30분이 비었습니다. 무엇을 합니까?", "You have half an hour free. What do you do?", "剛好有 30 分鐘空檔，你會做什麼？"],
      options: [
        { id: "read", text: ["気になっていた記事を読む", "궁금했던 기사를 읽는다", "Read something I'd been meaning to", "讀一直想看的文章"], add: { read: 3 } },
        { id: "learn", text: ["勉強や資格の問題を進める", "공부나 자격증 문제를 푼다", "Get on with studying", "念書或做證照題目"], add: { learn: 3 }, lean: { steady: 1, plan: 1 } },
        { id: "play", text: ["ゲームを 1 試合", "게임 한 판", "Play a match", "打一場遊戲"], add: { play: 3 } },
        { id: "make", text: ["写真・曲・ファイルを整理する", "사진, 곡, 파일을 정리한다", "Sort photos, music or files", "整理照片、音樂或檔案"], add: { make: 3 }, lean: { plan: 1 } },
      ],
    },
    {
      id: "new",
      text: ["知らないことに出会ったら", "모르는 것을 만나면?", "When you meet something you don't know", "遇到不懂的事情時"],
      options: [
        { id: "search", text: ["すぐ検索して、いくつか読み比べる", "바로 검색해 몇 가지를 비교해 읽는다", "Search at once and compare a few sources", "馬上搜尋，比較幾個來源"], add: { read: 2 }, lean: { check: 2 } },
        { id: "try", text: ["まず試して、だめなら調べる", "먼저 해 보고 안 되면 찾아본다", "Try it, and look it up if that fails", "先試試看，不行再查"], add: { learn: 2, play: 1 }, lean: { plan: -2 } },
        { id: "ask", text: ["知っている人に聞く", "아는 사람에게 묻는다", "Ask someone who knows", "問懂的人"], add: { play: 1 }, lean: { people: 2 } },
        { id: "note", text: ["書き留めて、あとでまとめて調べる", "적어 두고 나중에 한꺼번에 찾아본다", "Note it down and look it up later", "先記下來，之後再一起查"], add: { make: 2, learn: 1 }, lean: { plan: 2 } },
      ],
    },
    {
      id: "good",
      pick: 2,
      text: ["「やってよかった」と思うのは", "‘하길 잘했다’고 느끼는 때는?", "When do you feel it was worth it?", "什麼時候會覺得「值得了」？"],
      options: [
        { id: "know", text: ["人に説明できるようになった", "남에게 설명할 수 있게 됐다", "I can explain it to someone", "可以解釋給別人聽"], add: { read: 2, learn: 1 }, lean: { people: 1, depth: 1 } },
        { id: "can", text: ["できなかったことができた", "못하던 것을 할 수 있게 됐다", "I can do what I couldn't before", "做到以前做不到的事"], add: { learn: 2, play: 1 } },
        { id: "win", text: ["勝った、順位や数字が上がった", "이겼다, 순위나 수치가 올랐다", "I won, or my numbers went up", "贏了，或名次、數字上升"], add: { play: 2 }, lean: { check: 1 } },
        { id: "left", text: ["形のあるものが手元に残った", "형태 있는 것이 손에 남았다", "I have something to keep", "留下具體的成果"], add: { make: 2 } },
      ],
    },
    {
      id: "pace",
      text: ["新しく始めたことは、どう続きますか", "새로 시작한 일은 어떻게 이어집니까?", "How do new things go once you start them?", "開始新事物後，通常會怎麼樣？"],
      options: [
        { id: "daily", text: ["短い時間でも毎日やる", "짧아도 매일 한다", "A little every day", "每天做一點"], add: { learn: 1 }, lean: { steady: 2 } },
        { id: "burst", text: ["数日のうちに一気に進める", "며칠 사이에 단번에 진행한다", "All at once over a few days", "幾天內一口氣做完"], add: { make: 1 }, lean: { steady: -1, depth: 1 } },
        { id: "mood", text: ["気が向いたときに戻ってくる", "마음이 내킬 때 다시 돌아온다", "I come back when I feel like it", "有興致時才回來做"], add: { read: 1 }, lean: { steady: -2 } },
        { id: "many", text: ["次々に別のことを試す", "차례로 다른 것을 시도한다", "I move on to the next thing", "不斷嘗試別的東西"], add: { play: 1 }, lean: { depth: -2 } },
      ],
    },
    {
      id: "miss",
      pick: 2,
      text: ["いまの自分に足りないと思うのは", "지금 나에게 부족하다고 느끼는 것은?", "What do you feel is missing at the moment?", "你覺得自己現在缺少什麼？"],
      options: [
        { id: "time", text: ["まとまった時間", "넉넉한 시간", "A good stretch of time", "完整的時間"], add: {} },
        { id: "habit", text: ["続ける習慣", "이어 가는 습관", "The habit of keeping going", "持續的習慣"], add: {} },
        { id: "base", text: ["基礎の知識", "기초 지식", "The basics", "基礎知識"], add: {} },
        { id: "wide", text: ["いつもの範囲の外への関心", "평소 범위 밖에 대한 관심", "Interest beyond my usual circle", "對平常範圍以外的關心"], add: {} },
        { id: "look", text: ["やったことの振り返り", "한 일을 되돌아보기", "Looking back at what I did", "回顧做過的事"], add: {} },
      ],
    },
  ],
  types: [
    { axis: "read", name: ["読んで知りたい人", "읽고 알고 싶은 사람", "You'd rather read up", "喜歡閱讀吸收的人"], body: ["まず知ってから動きたい人です。NewsBridge で同じ出来事を何社かで読むと、いちばん向いた使い方になります。", "먼저 알고 나서 움직이고 싶은 사람입니다. NewsBridge에서 같은 일을 여러 매체로 읽는 것이 가장 잘 맞는 사용법입니다.", "You like to know before you act. Reading one event through several outlets in NewsBridge suits you best.", "你想先了解再行動。在 NewsBridge 用多家媒體讀同一件事，最適合你。"] },
    { axis: "learn", name: ["手を動かして覚える人", "직접 해 보며 익히는 사람", "You learn by doing", "動手學習的人"], body: ["読むだけでは物足りない人です。CoreLab なら、壊れた環境を直しながら覚えられます。壊しても困る相手はいません。", "읽기만으로는 아쉬운 사람입니다. CoreLab에서는 고장 난 환경을 고치며 익힐 수 있습니다. 망가뜨려도 곤란해지는 사람은 없습니다.", "Reading alone isn't enough for you. In CoreLab you learn by repairing broken systems, and nobody minds if you break them further.", "只用讀的不夠過癮。在 CoreLab 可以一邊修復壞掉的環境一邊學，弄壞了也不會影響任何人。"] },
    { axis: "play", name: ["遊びながら伸びる人", "놀면서 느는 사람", "You improve by playing", "在遊戲中進步的人"], body: ["勝ち負けや数字があると続く人です。VAL Tracker で 1 試合ごとに 1 つだけ直すことを決めると、伸びが見えやすくなります。", "승패나 수치가 있으면 이어 가는 사람입니다. VAL Tracker에서 한 경기마다 고칠 것을 하나만 정하면 성장이 잘 보입니다.", "A score keeps you going. Pick one thing to fix per match in VAL Tracker and the progress is easy to see.", "有輸贏和數字你就能持續。用 VAL Tracker 每場只決定一件要改的事，更容易看見進步。"] },
    { axis: "make", name: ["作って残したい人", "만들어 남기고 싶은 사람", "You like to make and keep", "喜歡製作保存的人"], body: ["形にして手元に置きたい人です。Y2 Converter で自分の動画や演奏を整理し、曲名やジャケットまでそろえると気持ちよく残せます。", "형태로 만들어 손에 두고 싶은 사람입니다. Y2 Converter로 내 동영상이나 연주를 정리하고 곡명과 재킷까지 맞추면 기분 좋게 남길 수 있습니다.", "You like having something to show for it. Use Y2 Converter to put your own videos and recordings in order, titles and covers included.", "你喜歡把東西做成形留在手邊。用 Y2 Converter 整理自己的影片或演奏，連曲名和封面都整理好，會很有滿足感。"] },
  ],
  gaps: [
    { when: { pick: "miss.time" }, name: ["時間が足りない", "시간이 부족하다", "Short of time", "時間不夠"], text: ["1 回 3 分で終わるものだけにします。NewsBridge の今日のまとめがちょうどその長さです。", "한 번에 3분이면 끝나는 것만 합니다. NewsBridge의 오늘의 요약이 딱 그 정도입니다.", "Stick to things that take three minutes. Today's digest in NewsBridge is about that long.", "只做三分鐘能完成的事。NewsBridge 的今日摘要差不多就是這個長度。"], href: "/news/digest" },
    { when: { pick: ["miss.habit", "pace.mood"] }, name: ["続ける習慣", "이어 가는 습관", "Keeping going", "持續的習慣"], text: ["量を決めずに、時刻だけ決めます。CoreLab の今日の 5 問は、続けた日数も残ります。", "양은 정하지 말고 시각만 정합니다. CoreLab의 오늘의 5문제는 이어 온 날수도 남습니다.", "Fix the time of day, not the amount. CoreLab's Today's 5 also keeps count of your days in a row.", "不訂量，只訂時間。CoreLab 的今日 5 題會記錄連續天數。"], href: "/infra/#/today" },
    { when: { pick: "miss.base" }, name: ["基礎の知識", "기초 지식", "The basics", "基礎知識"], text: ["CoreLab の力だめしで、どの分野から埋めるかを先に決めると遠回りしません。", "CoreLab의 실력 점검으로 어느 분야부터 채울지 먼저 정하면 돌아가지 않습니다.", "Take CoreLab's skills check first, so you know which area to fill in.", "先做 CoreLab 的能力檢測，決定從哪個領域補起，就不會繞遠路。"], href: "/infra/#/survey" },
    { when: { pick: "miss.wide" }, name: ["いつもの範囲の外", "평소 범위 밖", "Beyond the usual", "平常範圍以外"], text: ["ニュース地図で、ふだん読まない国を 1 つ選んで 1 本だけ読みます。", "뉴스 지도에서 평소 읽지 않는 나라를 하나 골라 한 편만 읽습니다.", "Pick a country you never read about on the news map, and read one story.", "在新聞地圖選一個平常不看的國家，只讀一篇。"], href: "/news/map" },
    { when: { pick: "miss.look" }, name: ["振り返り", "되돌아보기", "Looking back", "回顧"], text: ["1 つ終わるたびに「次に変えること」を 1 行だけ書きます。この下のまとめも、ときどき答え直すと変化がわかります。", "하나를 끝낼 때마다 ‘다음에 바꿀 것’을 한 줄만 적습니다. 아래 요약도 가끔 다시 답하면 변화를 알 수 있습니다.", "After each thing, write one line on what to change. Answering these questions again now and then also shows what has shifted.", "每完成一件事，就寫一行「下次要改的地方」。偶爾重新作答下面的總結，也能看出變化。"] },
  ],
  advice: [
    { when: { top: "read" }, text: ["同じニュースを何社かで読み比べられます。", "같은 뉴스를 여러 매체로 비교해 읽을 수 있습니다.", "Compare how several outlets report the same story.", "可以比較多家媒體的同一則新聞。"], label: ["NewsBridge の読み比べ", "NewsBridge 비교 읽기", "Compare in NewsBridge", "NewsBridge 比較閱讀"], href: "/news/stories" },
    { when: { top: "learn" }, text: ["最初のミッションは、ログを 1 つ読むだけです。", "첫 미션은 로그 하나를 읽는 것뿐입니다.", "The first mission is just reading one log.", "第一個任務只要讀一份日誌。"], label: ["CoreLab を始める", "CoreLab 시작하기", "Start CoreLab", "開始 CoreLab"], href: "/infra/#/play/basics-01" },
    { when: { top: "play" }, text: ["自分の名前で検索すると、試合ごとの数字が見られます。", "내 이름으로 검색하면 경기별 수치를 볼 수 있습니다.", "Search your own name to see each match's numbers.", "搜尋自己的名字，就能看到每場比賽的數據。"], label: ["VAL Tracker を開く", "VAL Tracker 열기", "Open VAL Tracker", "開啟 VAL Tracker"], href: "/val/" },
    { when: { top: "make" }, text: ["形式の選び方がわかります。", "형식 고르는 방법을 알 수 있습니다.", "Find out which format to choose.", "了解該選哪種格式。"], label: ["Y2 Converter の診断", "Y2 Converter 진단", "Y2 Converter's questions", "Y2 Converter 診斷"], href: "/y2/survey" },
  ],
};
