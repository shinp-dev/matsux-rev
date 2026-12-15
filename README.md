## MatsuX Next（別構成の試験版）

ブックなしで動く新しい解析ソフトを [`next/`](next/README.md) に追加しました。旧版の使い方はこの下に残しています。

- [Windows x64 試験版](https://github.com/shinp-dev/matsux-rev/releases/tag/v0.2.0-preview.1)
- [Edax 4.6 ＋ ε3 Depth 40との対局ベンチ](next/verification/book-match/README.md)

# MatsuX Rev

[Windows x64 試験版 v0.1.0-preview.1](https://github.com/shinp-dev/matsux-rev/releases/tag/v0.1.0-preview.1) から ZIP を取得できます。SHA-256: a77a9ad2841f310e9496a47782b76eceb2f5c2f699ee8c31f7c6dfcbcfdcc50a

インストール不要。Windows x64（AVX2対応CPU）と Python 3 が必要。GPUはオプション（OpenCL 1.2対応）。今のEdax・アプリ・設定には上書きしない。定石ブックはなし。

## 実行（Windowsのコマンドプロンプト）
ZIPを展開し、そのフォルダーで次を実行。

    python analyze.py < sample.jsonl
    python analyze.py --mode all-moves --gpu < sample.jsonl

1行に1局面。JSONLの `{"board":"<64文字> X"}` または OBF1行。盤面は A1→H8、X=黒・O=白・-=空き、末尾の X/O は手番。出力の石差は手番側から見た値。PS=パス、--=終局。exact が true のときだけ完全読み。--baseline で旧相当（候補手評価は一手先から深さ7）、既定は深さ12を上限に有力手を優先する。全候補モードの序中盤は着手後の別々の探索なので、最善手のみモードより遅い。--gpu を付けても、8マス以下で全候補を完全読みする用途以外はCPU。GPUの初期化に失敗した場合もCPUで続ける。スマホアプリには組み込んでいない。

## ブックなしの精度（上流の完全解付き、15/20/25/30空きを均等に含む未調整1,000局面）
クラウドCPU・シングルスレッドの計測。速度は盤面送信から結果まで。Windows実機で同一プログラムの動作は確認したが、この1,000局面の精度テスト自体はクラウド。

| 設定 | 最善手 | 平均石損 | 評価値の平均絶対誤差 | 平均時間 |
|------|-------:|---------:|---------------------:|---------:|
| Edax 4.6 深さ7（旧相当） | 751/1000 | 1.094 | 4.107 | 4.58ms |
| Edax 4.6 深さ12・有力手優先（同梱） | 842/1000 | 0.574 | 2.614 | 6.06ms |
| Edax 4.7 + Egaroucid評価器・同じ探索設定（別試験） | 848/1000 | 0.554 | 2.370 | 7.45ms |

CPU上限150msで揃えると、Edax 4.6と別試験の4.7+Egaroucidは917→922件（平均石損0.240→0.224、差は確証なし）。上の改善は「旧設定から少し多く探索したとき」の結果で、GPUの効果ではない。

400局面の全候補比較でも、平均石損1.140→0.555、候補手評価の平均誤差4.148→2.858石、平均38.35→43.55ms。空き30マスだけでは候補手評価の平均誤差が3.565→3.899石に悪化したため、すべての局面で改善するとは言えない。序盤の別試験ではAI2系統が一致した84局面で最善手候補との一致54→70件（正解の完全読みではない）。

## Intel Arc実機の完全読み
CPU Edax 4.6（AVX2）とGPU試作v2を同一PCで比較。両者ウォームアップ済み、全合法手同時評価。152/152局面で全候補の結果が一致。セルフテストも、元のEdax評価係数込みで10,264件一致。以下は中央値。

| 残りマス | Edax CPU | Arc GPU | 件数 |
|---:|---:|---:|---:|
| 8 | 1.279ms | 0.362ms | 28 |
| 10 | 2.641ms | 1.894ms | 28 |
| 11 | 5.217ms | 10.922ms | 28 |
| 12 | 7.379ms | 24.447ms | 28 |
| 13 | 13.527ms | 56.585ms | 28 |
| 14 | 28.458ms | 172.991ms | 12 |

同じArcで深さ7の序中盤は、試作GPUの方が約2.3〜2.7倍遅い（空き24、36、48、各7局面、探索結果の石差は21/21一致）。GPUで序中盤の棋力が上がったという結果は出ていないため、CPUを使う。

## ソースとクレジット
- 上流Edax v4.6: https://github.com/abulmo/edax-reversi/tree/v4.6 （Richard Delorme、Toshihiko Okuhara、GPL-3.0-or-later、commit 713a434f13b3d15fb69c61b9ba3641aed82c496c）。元ソースとビルド用の追加コードを同梱。
- official-eval.dat: https://raw.githubusercontent.com/abulmo/edax-reversi/v4.7/bin/data/eval.dat 。v4.4リリースの評価係数と同一（SHA256 f8b2299612d9fa4414157e70e932636e33111c2602d0c2fc382a7d90ef21b792）。ブックではない。
- 正解参照: https://github.com/abulmo/edax-reversi/tree/v4.7/bin/problem 。別試験の評価器: https://github.com/Nyanyan/Egaroucid 。評価器切替はこのWindowsパッケージの既定機能ではない。


### このリポジトリからビルド
Visual Studioの「x64 Native Tools Command Prompt」で `source\build-win64.cmd` を実行します。公式評価係数を上記のリンクから取得して、リポジトリ直下に `official-eval.dat` として置き、README記載のSHA-256を照合してください。実行ファイルと評価係数はGit履歴に含めず、検証済みの配布ZIPはReleasesに置いています。
