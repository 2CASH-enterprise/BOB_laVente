"""
Lot 140 / 140 b — Immo100 : pages publiques de l'annuaire, écrites par le serveur pour que Google les lise.
Design « premium » validé le 21/12 : le plan de la ville (arrondissements de Lyon de part et d'autre du Rhône,
secteurs de Rennes de part et d'autre de la Vilaine) est l'élément signature ; couleurs du logo Immo100 (vert
profond #0A4F45, vert vif #2FD16B réservé aux actions et au quartier choisi) ; Bricolage Grotesque pour les titres,
Instrument Sans pour le texte. Pas de photos d'illustration.
"""
import json
from html import escape

from app.models.immo100 import DirectoryAgency
from app.services import immo100
from app.services.immo100_sirene import CITIES, all_zones

def fonts() -> str:
    """Lot 167 — polices hébergées par Immo100 (licence OFL) : aucune requête vers Google."""
    return f'<link href="{immo100.asset_url("polices.css")}" rel="stylesheet">'

CSS = """
:root{--pine:#0A4F45;--pine-2:#0F6357;--leaf:#2FD16B;--leaf-ink:#0A2E28;--paper:#F5F8F6;--mist:#E7F0EB;--ink:#10221D;--text:#3F514B;--stone:#586A64;--line:#D5E0DA;--mint:#CBEBDA}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--paper);color:var(--ink);font-family:'Instrument Sans',system-ui,sans-serif;font-size:16.5px;line-height:1.55;-webkit-font-smoothing:antialiased}
a{color:var(--pine)}a:hover{color:var(--ink)}
.d{font-family:'Bricolage Grotesque','Instrument Sans',system-ui,sans-serif;letter-spacing:-.02em}
.wrap{max-width:1312px;margin:0 auto;padding:0 clamp(20px,4.4vw,64px)}
:focus-visible{outline:3px solid var(--leaf);outline-offset:2px;border-radius:6px}
.skip{position:absolute;left:-9999px}.skip:focus{left:12px;top:12px;background:#fff;padding:8px 12px;z-index:9}
.top{display:flex;align-items:center;gap:14px;padding:22px 0;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:11px;text-decoration:none;color:inherit}
.brand img{width:38px;height:38px;border-radius:10px;display:block}
.brand b{display:block;font-size:21px;font-weight:800;line-height:1}.brand small{display:block;font-size:12px;margin-top:3px;color:var(--stone)}
.top nav{margin-left:auto;display:flex;gap:26px;align-items:center;font-size:15px;font-weight:600}
.top nav a{text-decoration:none;color:inherit}
.top nav a.pro{padding:9px 15px;border:1.5px solid currentColor;border-radius:12px}
.dark{background:var(--pine);color:#fff}.dark .brand small{color:#9FD9B8}.dark a{color:#fff}.dark .top nav a.pro{color:var(--leaf)}
@media(max-width:480px){.brand small{display:none}}
.top{position:relative}.menu-btn{display:none;margin-left:auto;background:none;border:1.5px solid currentColor;border-radius:12px;color:inherit;width:44px;height:44px;align-items:center;justify-content:center;cursor:pointer}
.dark .menu-btn{color:#fff;border-color:rgba(255,255,255,.45)}
@media(max-width:760px){.menu-btn{display:inline-flex}.top nav{display:none;position:absolute;right:0;top:calc(100% - 10px);z-index:20;flex-direction:column;align-items:stretch;gap:0;min-width:230px;background:#fff;color:var(--ink);border:1px solid var(--line);border-radius:16px;padding:8px;box-shadow:0 18px 40px rgba(10,46,40,.22)}
.top nav.open{display:flex}.top nav a,.dark .top nav a{display:block;color:var(--ink);padding:12px 14px;border-radius:10px;font-size:16px}.top nav a:hover{background:var(--mist)}
.top nav a.pro,.dark .top nav a.pro{border:0;margin-top:4px;background:var(--pine);color:#fff;text-align:center;padding:12px 14px;font-size:16px}}
h1{margin:0;font-weight:800;line-height:.98}
.hero h1{font-size:clamp(40px,6.2vw,76px)}
.page h1{font-size:clamp(36px,5vw,64px);line-height:1}
.lead{margin:20px 0 0;font-size:clamp(17px,1.6vw,20px);line-height:1.55;max-width:60ch}
.dark .lead{color:var(--mint)}
.muted{color:var(--stone)}
.crumbs{font-size:14px;color:var(--stone);margin:6px 0 12px}.crumbs a{color:var(--stone)}
.search{display:flex;background:#fff;border-radius:16px;padding:8px;max-width:640px;box-shadow:0 18px 40px rgba(3,30,26,.28);margin-top:32px}
.search label{flex:1;padding:8px 14px;display:flex;flex-direction:column;gap:2px;font-size:12.5px;font-weight:600;color:var(--stone)}
.search input{border:0;font:inherit;font-size:18px;color:var(--ink);padding:0;outline:none;background:transparent;width:100%}
.search button,.btn{font:inherit;font-weight:700;border:0;border-radius:12px;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;justify-content:center;min-height:48px}
.search button{background:var(--leaf);color:var(--leaf-ink);padding:0 26px;font-size:17px}
.search:focus-within{outline:3px solid var(--leaf);outline-offset:3px}
.search.light{box-shadow:none;border:1px solid var(--line)}
.try{margin-top:18px;display:flex;gap:12px;flex-wrap:wrap;font-size:15px}.dark .try{color:var(--mint)}.try a{font-weight:600}
@media(max-width:560px){.search{flex-direction:column;gap:6px}.search button{width:100%}}
.hero{padding-bottom:72px}
.hero-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,500px);gap:clamp(32px,5vw,72px);align-items:center;padding-top:40px}
@media(max-width:980px){.hero-grid{grid-template-columns:1fr}}
.plan-head{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:16px}
.plan-head b{font-size:22px}
.plan{position:relative;display:grid;gap:clamp(6px,1vw,12px)}
.plan.lyon{grid-template-columns:repeat(4,1fr);grid-template-rows:repeat(4,1fr);aspect-ratio:1}
.plan.rennes{grid-template-columns:repeat(3,1fr);grid-template-rows:repeat(3,1fr);aspect-ratio:1.25}
.plan .river{position:absolute;border-radius:3px;background:#1C7A6C;pointer-events:none}
.plan.lyon .river{left:calc(50% - 3px);top:-12px;bottom:-12px;width:6px}
.plan.rennes .river{top:calc(66.6% - 3px);left:-12px;right:-12px;height:6px}
.plan a{position:relative;z-index:1;display:flex;flex-direction:column;justify-content:space-between;border-radius:14px;padding:clamp(8px,1.1vw,14px);text-decoration:none;background:var(--pine-2);color:#E9F7EF;min-height:0}
.plan a b{font-size:clamp(17px,2.4vw,32px);font-weight:800;line-height:1}
.plan a span{font-size:clamp(11px,1vw,13px);opacity:.88}
.plan a:hover{background:#127466}
.plan a.on{background:var(--leaf);color:var(--leaf-ink)}
.plan.light .river{background:#BFE3D2}.plan.light a{background:#fff;color:var(--ink);border:1px solid var(--line)}.plan.light a:hover{border-color:var(--pine)}
.plan.light a.on{background:var(--leaf);border-color:var(--leaf);color:var(--leaf-ink)}
.plan-note{margin-top:14px;font-size:13px;color:#9FD9B8}.plan.light+.plan-note{color:var(--stone)}
.pledges{display:grid;grid-template-columns:repeat(3,1fr);gap:clamp(24px,4vw,48px);padding-top:64px}
.pledges h2{margin:0 0 10px;font-size:24px;font-weight:700}.pledges p{margin:0;color:var(--text)}
@media(max-width:800px){.pledges{grid-template-columns:1fr}}
.how{margin-top:72px;background:#fff;border:1px solid var(--line);border-radius:28px;padding:clamp(24px,4vw,48px);display:grid;grid-template-columns:minmax(0,340px) 1fr;gap:48px}
.how h2{margin:0;font-size:clamp(30px,3.4vw,44px);line-height:1.02;font-weight:800}
.how ol{margin:0;padding:0;list-style:none;display:grid;grid-template-columns:repeat(3,1fr);gap:28px}
.how li b{font-size:40px;font-weight:800;color:var(--pine);display:block;line-height:1}
.how h3{margin:10px 0 6px;font-size:18px}.how p{margin:0;color:var(--text)}
@media(max-width:900px){.how,.how ol{grid-template-columns:1fr}}
.cities{display:grid;grid-template-columns:1fr 1fr;gap:20px;padding-top:56px}
.city{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;background:var(--mist);border-radius:24px;padding:30px;text-decoration:none;color:var(--ink)}
.city b{display:block;font-size:40px;font-weight:800;line-height:1}.city:hover{background:#DCEBE3}
@media(max-width:700px){.cities{grid-template-columns:1fr}}
.page{padding-top:8px}
.place-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(240px,380px);gap:clamp(32px,5vw,64px);align-items:start}
@media(max-width:900px){.place-grid{grid-template-columns:1fr}}
.prices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;max-width:640px;margin-top:28px}
.price{background:#fff;border:1px solid var(--line);border-radius:18px;padding:20px}
.price b{display:block;font-size:clamp(26px,3vw,36px);font-weight:800;margin:4px 0}
@media(max-width:520px){.prices{grid-template-columns:1fr}}
.est{background:var(--pine);color:#fff;border-radius:22px;padding:clamp(20px,2.4vw,28px);margin:26px 0 6px;max-width:720px;box-shadow:0 18px 40px rgba(10,79,69,.18);scroll-margin-top:16px}
.est .tag{display:inline-block;background:var(--leaf);color:var(--leaf-ink);font-weight:700;font-size:13px;border-radius:999px;padding:4px 12px;margin-bottom:12px}
.est h2{color:#fff;margin:0 0 6px;font-size:clamp(23px,2.4vw,28px);line-height:1.15;font-weight:700}.est>p{color:var(--mint);margin:0 0 16px}
.est form{display:flex;gap:10px;flex-wrap:wrap;align-items:stretch;margin:0}
.est fieldset{border:0;margin:0;padding:4px;display:flex;background:rgba(255,255,255,.1);border-radius:12px}
.est legend,.est .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.est fieldset label{position:relative}.est fieldset input{position:absolute;opacity:0;inset:0}
.est fieldset span{display:block;padding:11px 16px;border-radius:9px;font-weight:600;color:var(--mint);cursor:pointer}
.est fieldset input:checked+span{background:#fff;color:var(--pine)}.est fieldset input:focus-visible+span{outline:3px solid var(--leaf);outline-offset:1px}
.est .surf{display:flex;align-items:center;background:#fff;border-radius:12px;padding:0 14px;min-height:50px;color:var(--ink);font-weight:600}
.est .surf input{border:0;font:inherit;width:90px;padding:12px 0;color:var(--ink);background:transparent}.est .surf input:focus{outline:none}.est .surf:focus-within{outline:3px solid var(--leaf)}
.est .surf i{font-style:normal;color:var(--stone);font-weight:500}
.est button{font:inherit;font-weight:800;border:0;border-radius:12px;background:var(--leaf);color:var(--leaf-ink);padding:0 22px;min-height:50px;cursor:pointer}
.est .free{margin:12px 0 0;font-size:13px;color:var(--mint)}
.est-res{background:#fff;color:var(--text);border-radius:16px;padding:18px 20px;margin-top:18px}
.est-res .big{font-size:clamp(26px,3vw,34px);line-height:1.1;font-weight:800;color:var(--pine);margin:0}
.est-res .sub{color:var(--stone);font-size:14.5px;margin:8px 0 0}.est-res .sub b{color:var(--ink)}
.est-res .warn{font-size:13px;color:var(--stone);border-top:1px solid var(--line);margin:14px 0 0;padding-top:10px}
.est-res .cta{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.est-res .cta a{border-radius:12px;padding:12px 16px;font-weight:700;text-decoration:none}
.est-res .cta .go{background:var(--leaf);color:var(--leaf-ink)}.est-res .cta .more{border:1.5px solid var(--line);color:var(--pine);background:#fff}
@media(max-width:760px){.est{border-radius:18px}.est form>*{flex:1 1 100%}.est fieldset label{flex:1;text-align:center}.est .surf input{flex:1}}
.list-head{display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin:48px 0 6px;flex-wrap:wrap}
.list-head h2{margin:0;font-size:28px;font-weight:700}
.rows{border-bottom:1px solid var(--line)}
.row{display:grid;grid-template-columns:minmax(0,1fr) 170px 200px 110px;gap:20px;align-items:center;padding:18px 4px;border-top:1px solid var(--line);text-decoration:none;color:var(--ink)}
.row:hover{background:#fff}
.row .name{display:block;font-size:20px;font-weight:700;line-height:1.2}
.row .go{text-align:right;font-weight:700;color:var(--pine)}
.chip{justify-self:start;font-size:13px;font-weight:700;padding:4px 10px;border-radius:8px;background:#EDF1EF;color:var(--stone)}
.chip.ok{background:#DDF6E6;color:var(--pine)}
@media(max-width:820px){.row{grid-template-columns:1fr auto}.row .where,.row .go{display:none}.row .chip{grid-column:2;grid-row:1}}
.pager{display:flex;gap:8px;justify-content:center;margin:24px 0 0;flex-wrap:wrap}
.pager a,.pager span{min-width:44px;min-height:44px;display:inline-flex;align-items:center;justify-content:center;padding:0 14px;border-radius:12px;border:1.5px solid var(--line);text-decoration:none;font-weight:700;background:#fff}
.pager span[aria-current]{background:var(--pine);border-color:var(--pine);color:#fff}
.pager em{align-self:center;font-style:normal;color:var(--stone)}
.note{font-size:13.5px;color:var(--stone)}
.fiche-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,440px);gap:clamp(32px,5vw,64px);align-items:start}
@media(max-width:940px){.fiche-grid{grid-template-columns:1fr}}
.register{margin:32px 0 0;display:grid;grid-template-columns:minmax(120px,200px) 1fr;border-top:2px solid var(--ink)}
.register dt,.register dd{margin:0;padding:15px 0;border-bottom:1px solid var(--line)}.register dt{color:var(--stone)}.register dd{font-weight:600}
.claim{margin-top:36px;background:var(--mist);border-radius:22px;padding:26px;display:grid;grid-template-columns:1fr auto;gap:20px;align-items:center}
.claim h2{margin:0;font-size:26px;font-weight:700}.claim p{margin:8px 0 0;color:var(--text)}
@media(max-width:620px){.claim{grid-template-columns:1fr}}
.btn.pine{background:var(--pine);color:#fff;padding:0 22px}.btn.leaf{background:var(--leaf);color:var(--leaf-ink);padding:0 22px;width:100%}
.btn.line{background:#fff;color:var(--pine);border:1.5px solid var(--pine);padding:0 22px}
.panel{position:sticky;top:20px;background:#fff;border:1px solid var(--line);border-radius:24px;padding:clamp(20px,2.4vw,30px);box-shadow:0 24px 48px rgba(10,79,69,.08)}
.bobbox{background:var(--pine);color:#fff;border-radius:18px;padding:18px;margin:14px 0 16px}.bobhead{display:flex;align-items:center;gap:10px}
.bobav{width:38px;height:38px;border-radius:50%;background:rgba(255,255,255,.16);display:flex;align-items:center;justify-content:center;font-weight:800;flex:none}
.bobhead b{display:block;font-size:16px}.bobhead span{font-size:13px;color:#CBEBDA}.bobbox p{margin:10px 0 12px;font-size:14px;line-height:1.5;color:#E4F6ED}
.bobbox .btn{width:100%}.or{display:flex;align-items:center;gap:10px;color:var(--stone);font-size:13.5px;margin:0 0 6px}.or:before,.or:after{content:"";flex:1;height:1px;background:var(--line)}
.panel h2{margin:12px 0 6px;font-size:28px;font-weight:700;line-height:1.1}
.state{display:flex;align-items:center;gap:10px;font-weight:700;color:var(--pine);margin:0}.state i{width:10px;height:10px;border-radius:50%;background:var(--leaf)}
.state.off{color:var(--stone)}.state.off i{background:#B5C3BD}
.pills{display:flex;flex-wrap:wrap;gap:8px;border:0;margin:0 0 12px;padding:0}
.pills legend{position:absolute;left:-9999px}
.pills label{position:relative}.pills input{position:absolute;opacity:0;inset:0;margin:0}
.pills span{display:inline-block;padding:9px 14px;border-radius:10px;border:1px solid var(--line);font-weight:600;cursor:pointer}
.pills input:checked+span{background:var(--pine);border-color:var(--pine);color:#fff}
.pills input:focus-visible+span{outline:3px solid var(--leaf);outline-offset:2px}
.field{display:flex;flex-direction:column;gap:6px;font-size:13.5px;font-weight:600;margin:0 0 10px;color:var(--text)}
.field input,.field textarea,.field select{font:inherit;font-size:16px;font-weight:400;color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:11px 13px;min-height:46px;background:#fff;width:100%}
.field textarea{min-height:96px;resize:vertical}
.two{display:grid;grid-template-columns:1fr 1fr;gap:10px}@media(max-width:420px){.two{grid-template-columns:1fr}}
.check{display:flex;gap:10px;align-items:flex-start;font-size:14px;color:var(--text);margin:6px 0 16px}.check input{width:20px;height:20px;margin:1px 0 0;flex:0 0 20px;accent-color:var(--pine)}
.msg{margin:12px 0 0;padding:12px 14px;border-radius:12px;font-size:15px}.msg.ok{background:#DDF6E6;color:var(--pine)}.msg.err{background:#FDE7E4;color:#8A1C10}
.trap{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}
.near{display:flex;flex-direction:column;margin-top:8px}
.near a{display:flex;justify-content:space-between;gap:12px;padding:14px 0;border-top:1px solid var(--line);text-decoration:none;color:var(--ink)}
.near a b{display:block;font-size:17px}.near a span{font-size:14px;color:var(--stone)}
.forms form{margin-top:14px;background:#fff;border:1px solid var(--line);border-radius:18px;padding:20px}
.linkbtn{background:none;border:0;padding:0;font:inherit;font-size:14px;color:var(--pine);text-decoration:underline;cursor:pointer;min-height:44px}
.prose{max-width:68ch}.prose p,.prose li{color:var(--text)}
.prose.legal{max-width:78ch}.prose.legal h2{margin:34px 0 10px;font-size:24px}.legal-table{overflow-x:auto;margin:14px 0}
.legal-table table{border-collapse:collapse;width:100%;font-size:14px;min-width:640px}.legal-table th,.legal-table td{border:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
.legal-table th{background:var(--mist)}
footer.end{margin-top:72px;border-top:1px solid var(--line);padding:26px 0 36px;font-size:14px;color:var(--stone)}
footer.end .wrap{display:flex;justify-content:space-between;gap:12px 24px;flex-wrap:wrap}footer.end a{color:var(--stone);margin-right:18px}
.badge{display:inline-flex;align-items:center;gap:7px;font-size:14px;font-weight:700;color:var(--pine);background:#DDF6E6;border-radius:999px;padding:5px 12px 5px 8px;margin:0 0 14px}
.badge svg{flex:0 0 18px}
.idline{display:flex;gap:18px;align-items:center;margin-bottom:6px}
.idline img{width:72px;height:72px;border-radius:18px;object-fit:cover;border:1px solid var(--line);background:#fff}
.cover{margin:28px 0 0;border-radius:22px;overflow:hidden;aspect-ratio:16/7;background:var(--mist)}.cover img{width:100%;height:100%;object-fit:cover;display:block}
.about{margin:24px 0 0;font-size:17.5px;color:var(--text);max-width:62ch;white-space:pre-line}
.contact-line{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px}
.listings{margin-top:44px}.listings h2{margin:0 0 16px;font-size:26px;font-weight:700}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:18px}
.card{background:#fff;border:1px solid var(--line);border-radius:18px;overflow:hidden}
.card .ph{aspect-ratio:4/3;background:var(--mist);display:flex;align-items:center;justify-content:center;color:var(--stone);font-size:14px}.card .ph img{width:100%;height:100%;object-fit:cover;display:block}
.card div.t{padding:14px 16px}.card b{display:block;font-size:20px;font-weight:800}.card span{color:var(--text);font-size:15px}
.steps{display:flex;gap:8px;margin:28px 0 30px;padding:0;list-style:none;flex-wrap:wrap}
.steps li{display:flex;align-items:center;gap:9px;padding:8px 14px 8px 8px;border-radius:999px;background:#fff;border:1px solid var(--line);font-weight:600;color:var(--stone);font-size:15px}
.steps li b{width:26px;height:26px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;background:var(--mist);font-size:14px;color:var(--pine)}
.steps li[aria-current]{border-color:var(--pine);color:var(--ink)}.steps li[aria-current] b{background:var(--pine);color:#fff}
.steps li.done b{background:var(--leaf);color:var(--leaf-ink)}
.claim-card{background:#fff;border:1px solid var(--line);border-radius:24px;padding:clamp(20px,3vw,36px);max-width:680px}
.claim-card h2{margin:0 0 6px;font-size:28px;font-weight:700}
.method{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;padding:16px;border:1.5px solid var(--line);border-radius:16px;margin:0 0 10px;cursor:pointer}
.method input{margin:3px 0 0;width:20px;height:20px;accent-color:var(--pine)}.method b{font-size:17px}.method span{grid-column:2;color:var(--text);font-size:15px}
.method:has(input:checked){border-color:var(--pine);background:#F2FAF6}
.method em{grid-column:2;font-style:normal;font-size:13px;font-weight:700;color:var(--pine)}
.code-input{font-family:'Bricolage Grotesque',system-ui,sans-serif!important;font-size:30px!important;letter-spacing:.3em;text-align:center;max-width:260px}
.side-note{background:var(--mist);border-radius:20px;padding:24px}.side-note h3{margin:0 0 8px;font-size:19px}.side-note p{margin:0 0 10px;color:var(--text)}
.jhead{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;flex-wrap:wrap;margin-top:8px}
.jhead h1{font-size:clamp(44px,6vw,72px)}
.filters{display:flex;gap:8px;flex-wrap:wrap}.filters a{padding:9px 14px;border-radius:10px;font-weight:600;border:1px solid var(--line);background:#fff;text-decoration:none;color:var(--ink)}
.filters a[aria-current]{background:var(--pine);border-color:var(--pine);color:#fff}
.tag{display:inline-block;font-size:13px;font-weight:700;padding:4px 10px;border-radius:8px;background:#DDF6E6;color:var(--pine)}
.tag.GUIDE{background:var(--mist);color:var(--text)}.tag.QUARTIER{background:#FFF1D6;color:#7A4B00}.tag.AGENCES{background:#E4ECFF;color:#1F3B8A}
.jvis.AGENCES{background:linear-gradient(135deg,var(--pine),#12665A)}.jvis.AGENCES b{color:#fff}.box.agences-box{border:2px solid var(--leaf)}
.feature{margin-top:36px;background:var(--pine);color:#fff;border-radius:28px;padding:clamp(24px,4vw,44px);display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,520px);gap:clamp(24px,4vw,48px);align-items:center;text-decoration:none}
.feature h2{margin:16px 0 12px;font-size:clamp(30px,3.6vw,46px);line-height:1.02;font-weight:800}.feature p{margin:0;color:var(--mint)}.feature:hover{color:#fff}
@media(max-width:900px){.feature{grid-template-columns:1fr}}
.jbars{display:grid;gap:9px}.jbar{display:grid;grid-template-columns:62px 1fr 112px;gap:12px;align-items:center;font-size:14.5px}
.jbar i{display:block;height:14px;border-radius:4px;background:#BFE3D2}.jbar.on i{background:var(--leaf);height:18px}.jbar b,.jbar span{font-weight:600}.jbar span{text-align:right}
.dark-bars .jbar{color:#E9F7EF}.dark-bars .jbar i{background:#1C7A6C}.dark-bars .jbar.on i{background:var(--leaf)}
.panel-dark{background:var(--pine-2);border-radius:20px;padding:22px}
.jcards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px;margin-top:28px}@media(max-width:980px){.jcards{grid-template-columns:1fr 1fr}}@media(max-width:640px){.jcards{grid-template-columns:1fr}}
.jcard{background:#fff;border:1px solid var(--line);border-radius:22px;padding:14px 14px 20px;text-decoration:none;color:var(--ink);display:block}
.jcard:hover{border-color:var(--pine);color:var(--ink)}
.jvis{height:170px;border-radius:16px;display:flex;align-items:flex-end;padding:18px;background:var(--mist);overflow:hidden}
.jvis.PRIX{background:var(--pine);align-items:center}.jvis.QUARTIER{background:#FFF1D6}
.jvis>b{font-size:40px;font-weight:800;line-height:.95;color:var(--pine)}.jvis.QUARTIER>b{color:#7A4B00}
.jcard h3{margin:12px 6px 8px;font-size:22px;line-height:1.15;font-weight:700}.jcard p{margin:0 6px;color:var(--text);font-size:15px}.jcard .meta{margin-top:12px;color:var(--stone);font-size:13.5px}
.article-grid{display:grid;grid-template-columns:minmax(0,760px) minmax(260px,380px);gap:clamp(32px,5vw,72px);align-items:start}@media(max-width:980px){.article-grid{grid-template-columns:1fr}}
.article h1{font-size:clamp(36px,5vw,56px);line-height:1.02;margin-top:16px}
.article .chapo{margin:18px 0 0;font-size:20px;color:var(--text);line-height:1.5}
.article .meta{margin:16px 0 0;color:var(--stone);font-size:14.5px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:30px}@media(max-width:700px){.kpis{grid-template-columns:1fr 1fr}}
.kpi{background:#fff;border:1px solid var(--line);border-radius:18px;padding:16px}.kpi span{color:var(--stone);font-size:14px}.kpi b{display:block;font-size:clamp(20px,2vw,26px);margin:6px 0 2px;font-weight:800;white-space:nowrap}.kpi small{font-size:13px;color:var(--stone)}
.figure{margin:30px 0 0;background:#fff;border:1px solid var(--line);border-radius:22px;padding:24px}.figure figcaption{font-weight:700;margin-bottom:16px}
.prose-a h2{font-size:clamp(24px,2.6vw,30px);margin:36px 0 10px;font-weight:700;line-height:1.15}.prose-a p,.prose-a li{font-size:18px;line-height:1.65;color:var(--text)}.prose-a p{margin:0 0 16px}
.note-box{margin-top:30px;background:var(--mist);border-radius:18px;padding:20px 22px;font-size:15.5px;color:var(--text)}
.side{position:sticky;top:20px;display:flex;flex-direction:column;gap:18px}.side .box{background:#fff;border:1px solid var(--line);border-radius:22px;padding:22px}
.side .box h2{margin:0 0 6px;font-size:22px;font-weight:700}.side .dark-box{background:var(--pine);color:#fff;border-radius:22px;padding:22px}.side .dark-box a{color:var(--mint);display:block;margin-top:12px}
.ask{text-align:center;padding:36px 0 8px;max-width:980px;margin:0 auto}
.ask h1{font-size:clamp(42px,6.4vw,76px)}
.ask .lead{margin-left:auto;margin-right:auto}
.projects{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin:30px 0 0;border:0;padding:0}
.projects legend{position:absolute;left:-9999px}
.projects label{position:relative}.projects input{position:absolute;opacity:0;inset:0;margin:0;cursor:pointer}
.projects span{display:inline-block;padding:10px 18px;border-radius:999px;font-weight:600;border:1px solid rgba(255,255,255,.25);background:rgba(255,255,255,.08);color:#E9F7EF;cursor:pointer}
.projects input:checked+span{background:var(--leaf);border-color:var(--leaf);color:var(--leaf-ink)}
.projects input:focus-visible+span{outline:3px solid #fff;outline-offset:2px}
.askbox{margin:18px auto 0;max-width:840px;background:#fff;border-radius:22px;padding:10px 10px 10px 22px;display:flex;align-items:center;gap:12px;box-shadow:0 20px 50px rgba(3,30,26,.35)}
.askbox textarea{flex:1;border:0;font:inherit;font-size:18px;color:var(--ink);resize:none;min-height:30px;max-height:120px;padding:8px 0;outline:none;background:transparent}
.askbox:focus-within{outline:3px solid var(--leaf);outline-offset:3px}
.askbox button{font:inherit;font-weight:700;border:0;border-radius:14px;background:var(--leaf);color:var(--leaf-ink);padding:14px 22px;font-size:16px;cursor:pointer;min-height:48px}
@media(max-width:600px){.askbox{flex-direction:column;align-items:stretch;padding:14px}.askbox button{width:100%}}
.band{margin-top:40px;background:#fff;border:1px solid var(--line);border-radius:24px;padding:clamp(20px,3vw,30px);display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,560px);gap:28px;align-items:center}
.band h2{margin:6px 0;font-size:clamp(24px,2.6vw,30px);font-weight:800;line-height:1.05}.band p{margin:0;color:var(--text)}.band .kicker{color:var(--pine);font-weight:700}
@media(max-width:860px){.band{grid-template-columns:1fr}}
.find{display:flex;background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:6px;gap:6px}
.find input{flex:1;border:0;background:transparent;font:inherit;font-size:16px;padding:8px 10px;outline:none;min-width:0}
.find:focus-within{outline:3px solid var(--leaf);outline-offset:2px}
.find button{font:inherit;font-weight:700;border:0;border-radius:10px;background:var(--pine);color:#fff;padding:0 18px;min-height:44px;cursor:pointer}
@media(max-width:600px){.find{flex-direction:column}.find button{width:100%}}
.suggest{margin:8px 0 0;padding:0;list-style:none;background:#fff;border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:0 12px 30px rgba(10,79,69,.1)}
.suggest li a{display:flex;justify-content:space-between;gap:12px;padding:11px 14px;border-top:1px solid #EDF1EF;text-decoration:none;color:var(--ink)}
.suggest li:first-child a{border-top:0}.suggest li a:hover,.suggest li a:focus{background:var(--mist)}.suggest em{font-style:normal;color:var(--pine);font-weight:700;font-size:14px;white-space:nowrap}
.crit{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:14px}
.crit a,.crit span.c{display:inline-flex;align-items:center;gap:8px;padding:8px 14px;border-radius:999px;background:var(--pine);color:#fff;font-weight:600;font-size:15px;text-decoration:none}
.crit a b{font-weight:400;opacity:.8}.crit a:hover{background:#127466;color:#fff}
.carousel{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(260px,300px);gap:18px;overflow-x:auto;scroll-snap-type:x mandatory;padding:4px 2px 14px;margin-top:18px}
.lcard{scroll-snap-align:start;background:#fff;border:1px solid var(--line);border-radius:20px;overflow:hidden;display:flex;flex-direction:column}
.lcard .ph{height:190px;background:var(--mist);display:flex;align-items:center;justify-content:center;color:var(--stone);font-size:14px}.lcard .ph img{width:100%;height:100%;object-fit:cover}
.lcard .t{padding:16px;display:flex;flex-direction:column;gap:4px;flex:1}.lcard b{font-size:24px;font-weight:800}.lcard .ag{margin-top:6px;font-size:13.5px;color:var(--stone)}
.lcard .acts{display:flex;flex-direction:column;gap:8px;margin-top:auto;padding-top:12px}
.two-panels{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-top:28px}@media(max-width:820px){.two-panels{grid-template-columns:1fr}}
.box-w{background:#fff;border:1px solid var(--line);border-radius:20px;padding:22px}.box-w h2,.box-g h2{margin:0 0 4px;font-size:24px;font-weight:700}
.box-g{background:var(--pine);color:#fff;border-radius:20px;padding:22px}.box-g p{color:var(--mint)}
.figs{display:flex;gap:28px;flex-wrap:wrap;margin-top:10px}.figs b{display:block;font-size:30px;font-weight:800}.figs span{color:var(--stone);font-size:13.5px}
.qrow{display:grid;grid-template-columns:180px 1fr;gap:16px;padding:14px 0;border-top:1px solid #EDF1EF;align-items:center}.qrow:first-child{border-top:0}
@media(max-width:640px){.qrow{grid-template-columns:1fr;gap:8px}}
.opts{display:flex;gap:8px;flex-wrap:wrap;border:0;margin:0;padding:0}.opts legend{position:absolute;left:-9999px}
.opts label{position:relative}.opts input{position:absolute;opacity:0;inset:0;margin:0;cursor:pointer}
.opts span{display:inline-block;padding:9px 15px;border-radius:999px;border:1px solid var(--line);background:#fff;font-weight:600;cursor:pointer}
.opts input:checked+span{background:var(--pine);border-color:var(--pine);color:#fff}.opts input:focus-visible+span{outline:3px solid var(--leaf);outline-offset:2px}
.pick{display:grid;grid-template-columns:24px 1fr;gap:6px 14px;align-items:start;padding:14px 0;border-top:1px solid #EDF1EF}
.pick input{margin-top:3px}.pick .chip{grid-column:2;justify-self:start}
.pick input{width:20px;height:20px;accent-color:var(--pine)}.pick small{display:block;color:var(--stone);font-size:14px}
.pick .chip{white-space:nowrap}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;transition:none!important}}
"""

# Plans : (slug de zone, étiquette, colonne, ligne, largeur, hauteur) sur une grille ; la rivière sépare les rives.
PLANS = {
    "lyon": {"river": "le Rhône", "tiles": [
        ("lyon-9e", "9e", 1, 1, 1, 2), ("lyon-4e", "4e", 2, 1, 1, 1), ("lyon-1er", "1er", 2, 2, 1, 1),
        ("lyon-6e", "6e", 3, 1, 1, 2), ("lyon-5e", "5e", 1, 3, 1, 1), ("lyon-2e", "2e", 2, 3, 1, 1),
        ("lyon-3e", "3e", 3, 3, 1, 1), ("lyon-8e", "8e", 4, 3, 1, 2), ("lyon-7e", "7e", 2, 4, 2, 1)]},
    "rennes": {"river": "la Vilaine", "tiles": [
        ("rennes-35000", "35000", 1, 1, 2, 2), ("rennes-35700", "35700", 3, 1, 1, 2),
        ("rennes-35200", "35200", 1, 3, 3, 1)]},
}


def e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def header(dark: bool = False) -> str:
    links = "".join(f'<a class="opt" href="{e(immo100.place_url(slug))}">{e(c["label"])}</a>' for slug, c in CITIES.items())
    return (f'<header class="top"><a class="brand" href="{e(immo100.url())}"><img src="{e(immo100.asset_url("icone.svg"))}" '
            f'alt="" width="38" height="38"><span><b class="d">Immo100</b><small>L\'annuaire des agences immobilières</small>'
            f'</span></a><button class="menu-btn" type="button" aria-label="Ouvrir le menu" aria-expanded="false" aria-controls="menu-nav">'
            f'<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="5" r="2" fill="currentColor"/>'
            f'<circle cx="12" cy="12" r="2" fill="currentColor"/><circle cx="12" cy="19" r="2" fill="currentColor"/></svg></button>'
            f'<nav id="menu-nav" aria-label="Navigation principale">{links}<a class="opt" href="{e(immo100.url("prix-m2/"))}">Prix au m²</a>'
            f'<a class="opt" href="{e(immo100.url("journal/"))}">Le journal</a>'
            f'<a class="pro" href="{e(immo100.url("agences/"))}">Vous êtes une agence</a></nav></header>' + MENU_SCRIPT)


# Lot 150 c : sur téléphone, le menu s'ouvre par un bouton « trois points » (« Comment nous classons » reste dans le pied de page).
MENU_SCRIPT = """<script>(function(){var b=document.querySelector('.top .menu-btn'),n=document.getElementById('menu-nav');if(!b||!n)return;
function set(o){n.classList.toggle('open',o);b.setAttribute('aria-expanded',o?'true':'false');b.setAttribute('aria-label',o?'Fermer le menu':'Ouvrir le menu');}
b.addEventListener('click',function(ev){ev.stopPropagation();set(!n.classList.contains('open'));});
document.addEventListener('click',function(ev){if(!n.contains(ev.target))set(false);});
document.addEventListener('keydown',function(ev){if(ev.key==='Escape'){set(false);b.focus();}});})();</script>"""


def social_footer() -> str:
    """Lot 158 : « Suivre Immo100 » sur Facebook (et Instagram quand il existera)."""
    return "".join(f'<a href="{e(link)}" rel="noopener" target="_blank">Suivre Immo100 sur {e(label)}</a>'
                   for label, link in immo100.social_links())


def report_url(page: str | None = None) -> str:
    """Lot 169 — « Signaler un contenu » (DSA, article 16), avec la page d'où l'on vient."""
    from urllib.parse import quote

    base = immo100.url("signaler/")
    return f"{base}?page={quote(page, safe='')}" if page else base


def layout(*, title: str, description: str, canonical: str, body: str, jsonld: list | None = None,
           robots: str = "index,follow", prev_url: str | None = None, next_url: str | None = None) -> str:
    ld = "".join(f'<script type="application/ld+json">{json.dumps(item, ensure_ascii=False)}</script>' for item in (jsonld or []))
    links = (f'<link rel="prev" href="{e(prev_url)}">' if prev_url else "") + \
            (f'<link rel="next" href="{e(next_url)}">' if next_url else "")
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta name="robots" content="{e(robots)}">
<meta name="theme-color" content="#0A4F45">
<link rel="canonical" href="{e(canonical)}">{links}
<meta property="og:type" content="website"><meta property="og:site_name" content="Immo100">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{e(canonical)}"><meta property="og:image" content="{e(immo100.asset_url('immo100-logo.jpg'))}">
<link rel="icon" href="{e(immo100.asset_url('icone.svg'))}" type="image/svg+xml">
<link rel="icon" href="{e(immo100.asset_url('icone-32.png'))}" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="{e(immo100.asset_url('apple-touch-icon.png'))}">
{fonts()}
<style>{CSS}</style>{ld}
</head>
<body>
<a class="skip" href="#contenu">Aller au contenu</a>
{body}
<footer class="end"><div class="wrap"><span>Immo100 ne vend pas de biens et ne touche aucune commission.</span>
<span><a href="{e(immo100.url('prix-m2/'))}">Prix au m²</a><a href="{e(immo100.url('classement/'))}">Comment nous classons les agences</a><a href="{e(immo100.url('mentions-legales/'))}">Mentions légales</a><a href="{e(immo100.url('cgu/'))}">Conditions d'utilisation</a><a href="{e(immo100.url('confidentialite/'))}">Confidentialité</a><a href="{e(report_url(canonical))}" rel="nofollow">Signaler un contenu</a>{social_footer()}</span></div></footer>
</body>
</html>"""


def search_form(value: str = "", light: bool = False) -> str:
    return (f'<form class="search{" light" if light else ""}" action="{e(immo100.url("recherche/"))}" method="get" role="search">'
            f'<label>Ville, quartier ou nom d\'agence<input name="q" value="{e(value)}" maxlength="80" '
            f'placeholder="Lyon 3e, Croix-Rousse, Rennes…" autocomplete="off"></label>'
            f'<button type="submit">Voir les agences</button></form>')


def plan(city: str, zone_counts: dict, selected: str | None = None, light: bool = False, counts: bool = True) -> str:
    conf = PLANS[city]
    zones = all_zones()
    tiles = []
    for slug, label, col, row, w, h in conf["tiles"]:
        n = zone_counts.get(slug, 0)
        name = zones[slug]["label"]
        sub = f"<span>{plural(n, 'agence')}</span>" if counts else ""
        current = ' aria-current="page"' if slug == selected else ""
        tiles.append(f'<a class="{"on" if slug == selected else ""}" href="{e(immo100.place_url(slug))}" '
                     f'style="grid-column:{col} / span {w};grid-row:{row} / span {h}" '
                     f'aria-label="{e(name)} : {plural(n, "agence")}"{current}><b class="d">{e(label)}</b>{sub}</a>')
    return (f'<div class="plan {city}{" light" if light else ""}"><i class="river" aria-hidden="true"></i>{"".join(tiles)}</div>'
            f'<p class="plan-note">Le trait clair suit {conf["river"]}. Choisissez un quartier pour voir ses agences.</p>')


def crumbs(items: list[tuple[str, str | None]]) -> tuple[str, dict]:
    html = " / ".join(f'<a href="{e(link)}">{e(label)}</a>' if link else f'<span aria-current="page">{e(label)}</span>'
                      for label, link in items)
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": label, **({"item": link} if link else {})}
        for i, (label, link) in enumerate(items)]}
    return f'<nav class="crumbs" aria-label="Fil d\'Ariane">{html}</nav>', ld


def agency_row(agency: DirectoryAgency, extra: str | None = None) -> str:
    zone = all_zones().get(agency.zone or "")
    where = extra or (zone["label"] if zone else agency.commune or "")
    chip = ('<span class="chip ok">Agence vérifiée</span>' if immo100.verified(agency)
            else '<span class="chip ok">Reçoit les demandes</span>' if immo100.reachable(agency)
            else '<span class="chip">Pas encore joignable</span>')
    return (f'<a class="row" href="{e(immo100.agency_url(agency))}"><span><span class="name d">{e(agency.name)}</span>'
            f'<span class="muted">{e(agency.address or "")}</span></span><span class="where muted">{e(where)}</span>'
            f'{chip}<span class="go">Voir la fiche</span></a>')


def pager(base: str, page: int, pages: int) -> str:
    if pages <= 1:
        return ""
    parts, last = [], 0
    for n in range(1, pages + 1):
        if n in (1, pages) or abs(n - page) <= 2:
            if last and n - last > 1:
                parts.append("<em>…</em>")
            parts.append(f'<span aria-current="page">{n}</span>' if n == page
                         else f'<a href="{e(base if n == 1 else f"{base}?page={n}")}">{n}</a>')
            last = n
    return f'<nav class="pager" aria-label="Pages">{"".join(parts)}</nav>'


ASK_PROJECTS = (("ACHAT", "Acheter"), ("LOCATION", "Louer"), ("VENTE", "Vendre"), ("ESTIMER", "Faire estimer"))


def ask_form(value: str = "", projet: str = "ACHAT") -> str:
    """Lot 144 — « Que cherchez-vous ? » : un projet et une phrase ; le serveur en tire les critères."""
    pills = "".join(f'<label><input type="radio" name="projet" value="{k}"{" checked" if k == projet else ""}><span>{v}</span></label>'
                    for k, v in ASK_PROJECTS)
    return (f'<form action="{e(immo100.url("chercher/"))}" method="get" role="search"><fieldset class="projects">'
            f'<legend>Votre projet</legend>{pills}</fieldset><div class="askbox"><label for="ask-q" class="skip">Votre recherche</label>'
            f'<textarea id="ask-q" name="q" rows="1" maxlength="300" placeholder="Par exemple : un T3 avec balcon à la Croix-Rousse, '
            f'350 000 € maximum">{e(value)}</textarea><button type="submit">Voir les biens</button></div></form>'
            + """<script>(function(){var t=document.getElementById('ask-q');if(!t)return;t.addEventListener('keydown',function(ev){
if(ev.key==='Enter'&&!ev.shiftKey){ev.preventDefault();t.form.submit();}});})();</script>""")


AGENCY_SCRIPT = """<script>(function(){
  var f=document.getElementById('find-agency'); if(!f) return;
  var i=f.querySelector('input'), list=document.getElementById('find-list'), timer=null, API=%(api)s;
  function render(items){ list.innerHTML=''; items.forEach(function(a){ var li=document.createElement('li'), x=document.createElement('a');
    x.href=a.verified?a.url:a.claim_url; var s=document.createElement('span'), b=document.createElement('b'); b.textContent=a.name;
    s.appendChild(b); s.appendChild(document.createTextNode(' · '+a.place)); var em=document.createElement('em');
    em.textContent=a.verified?'Fiche vérifiée':"C'est mon agence"; x.appendChild(s); x.appendChild(em); li.appendChild(x); list.appendChild(li); });
    list.hidden=!items.length; i.setAttribute('aria-expanded', String(!!items.length)); }
  i.addEventListener('input',function(){ clearTimeout(timer); var q=i.value.trim(); if(q.length<2){render([]);return;}
    timer=setTimeout(function(){ fetch(API+'agences?nom='+encodeURIComponent(q)).then(function(r){return r.ok?r.json():{agences:[]};})
      .then(function(j){render(j.agences||[]);}).catch(function(){}); },200); });
})();</script>"""


def agency_band(compact: bool = False) -> str:
    """Lot 144 — « Vous êtes une agence ? » : retrouver sa fiche en tapant son nom (suggestions), puis la revendiquer."""
    return (f'<section class="band" aria-labelledby="band-title"><div><p class="kicker">Vous êtes une agence immobilière ?</p>'
            f'<h2 class="d" id="band-title">Votre agence est déjà dans l\'annuaire.</h2><p>Retrouvez votre fiche, revendiquez-la '
            f'gratuitement et recevez les demandes de vos clients.</p></div><div><form id="find-agency" class="find" '
            f'action="{e(immo100.url("recherche/"))}" method="get" role="search"><label for="find-q" class="skip">Nom de votre agence</label>'
            f'<input id="find-q" name="q" maxlength="80" autocomplete="off" placeholder="Nom de votre agence" aria-controls="find-list" '
            f'aria-expanded="false"><button type="submit">Trouver ma fiche</button></form><ul class="suggest" id="find-list" hidden></ul></div>'
            f'</section>' + AGENCY_SCRIPT % {"api": json.dumps(immo100.api_url())})


def home_page(counts: dict, zone_counts: dict | None = None) -> str:
    zone_counts = zone_counts or {}
    lyon = counts.get("lyon", 0)
    city_cards = "".join(
        f'<a class="city" href="{e(immo100.place_url(slug))}"><span><b class="d">{e(c["label"])}</b>'
        f'<span class="muted">{plural(len(c["zones"]), "arrondissement" if slug == "lyon" else "secteur")}</span></span>'
        f'<span class="d" style="font-size:22px;font-weight:700">{plural(counts.get(slug, 0), "agence")}</span></a>'
        for slug, c in CITIES.items())
    body = f"""<div class="dark hero"><div class="wrap">{header(dark=True)}
<main id="contenu" class="ask"><h1 class="d">Que cherchez-vous ?</h1>
<p class="lead">Décrivez votre projet comme vous le diriez à une agence. Immo100 vous montre les biens des agences vérifiées et les agences du quartier.</p>
{ask_form()}
<p class="try" style="justify-content:center">Ou choisissez une ville : <a href="{e(immo100.place_url('lyon'))}">Lyon</a> <a href="{e(immo100.place_url('rennes'))}">Rennes</a></p>
</main></div></div>
<div class="wrap">{agency_band()}
<section class="hero-grid" style="padding-top:56px" aria-label="Les quartiers de Lyon"><div><h2 class="d" style="font-size:clamp(30px,3.4vw,44px);margin:0;font-weight:800;line-height:1.02">Toutes les agences immobilières de votre ville.</h2>
<p class="lead" style="color:var(--text)">Même celles qui ne sont pas encore inscrites. Choisissez un quartier, comparez les agences et écrivez-leur, gratuitement.</p>
{search_form(light=True)}</div><div><div class="plan-head"><b class="d">Lyon</b><span class="muted">{plural(lyon, 'agence')} recensée{'s' if lyon > 1 else ''}</span></div>
{plan('lyon', zone_counts, light=True)}</div></section>
<section class="pledges" aria-label="Nos engagements">
<div><h2 class="d">Aucune commission</h2><p>Immo100 ne vend pas de biens. Nous transmettons votre demande à l'agence, et c'est elle qui vous répond.</p></div>
<div><h2 class="d">Un classement sans paiement</h2><p>Aucune agence ne paie pour passer devant une autre. <a href="{e(immo100.url('classement/'))}">Nos critères sont publiés</a>.</p></div>
<div><h2 class="d">Des données publiques</h2><p>Chaque fiche part du registre officiel des entreprises (Sirene, Insee), puis l'agence la complète elle-même.</p></div>
</section>
<section class="how"><h2 class="d">Comment écrire à une agence</h2><ol>
<li><b class="d">1</b><h3>Choisissez un quartier</h3><p>Sur le plan ou par la recherche.</p></li>
<li><b class="d">2</b><h3>Ouvrez la fiche d'une agence</h3><p>Adresse, ancienneté, et si elle reçoit les demandes sur Immo100.</p></li>
<li><b class="d">3</b><h3>Écrivez votre demande</h3><p>L'agence la reçoit par e-mail et vous répond directement.</p></li></ol></section>
<section class="cities" aria-label="Villes">{city_cards}</section></div>"""
    return layout(title="Immo100 — l'annuaire des agences immobilières de Lyon et de Rennes",
                  description="Toutes les agences immobilières de Lyon et de Rennes, quartier par quartier : trouvez la "
                              "vôtre et écrivez-lui gratuitement. Immo100 ne vend pas de biens.",
                  canonical=immo100.url(), body=body,
                  jsonld=[{"@context": "https://schema.org", "@type": "WebSite", "name": "Immo100", "url": immo100.url(),
                           "potentialAction": {"@type": "SearchAction", "target": immo100.url("recherche/") + "?q={q}",
                                               "query-input": "required name=q"}}])


ESTIMATE_SCRIPT = """<script>(function(){
  var S=document.getElementById('estimer'); if(!S) return;
  var D=JSON.parse(document.getElementById('estimer-data').textContent), f=S.querySelector('form'), out=S.querySelector('.est-res');
  function fmt(n){ return String(n).replace(/\\B(?=(\\d{3})+(?!\\d))/g,'\\u00a0'); }
  function el(tag, cls, text){ var x=document.createElement(tag); if(cls) x.className=cls; if(text) x.textContent=text; return x; }
  function link(cls, href, text){ var a=el('a', cls, text); a.href=href; return a; }
  function strong(p, text){ p.appendChild(el('b', '', text)); }
  function show(){
    var kind=(f.querySelector('input[name=type]:checked')||{}).value, d=D.kinds[kind], s=parseInt(f.surface.value,10);
    out.textContent=''; out.hidden=false;
    var q=new URLSearchParams({objectif:'estimer', zone:D.zone, type:kind||''}); if(s) q.set('surface', s);
    var cta=el('div','cta'); cta.appendChild(link('go', D.vendre+'?'+q.toString(), D.cta));
    cta.appendChild(link('more', '#agences', 'Voir les agences de '+D.label));
    if(!d || !d.low){
      out.appendChild(el('p','sub', 'Pas assez de ventes de '+(kind==='MAISON'?'maisons':'appartements')+' \\u00e0 '+D.label+
        ' pour un ordre de grandeur fiable'+(d?' ('+d.count+' ventes en '+D.months+' mois)':'')+'. Une agence du quartier peut estimer votre bien.'));
      out.appendChild(cta); return;
    }
    if(!(s>=D.min && s<=D.max)){ out.appendChild(el('p','sub','Indiquez une surface entre '+D.min+' et '+fmt(D.max)+' m\\u00b2.')); f.surface.focus(); return; }
    var lo=Math.round(d.low*s/1000)*1000, hi=Math.round(d.high*s/1000)*1000;
    out.appendChild(el('p','big d','Entre '+fmt(lo)+'\\u00a0\\u20ac et '+fmt(hi)+'\\u00a0\\u20ac'));
    var p=el('p','sub'); p.appendChild(document.createTextNode('Pour '+d.one+' de ')); strong(p, s+'\\u00a0m\\u00b2');
    p.appendChild(document.createTextNode(' \\u00e0 '+D.label+' : la moiti\\u00e9 des '+d.count+' '+d.sold+' '+d.period+' l\\u2019ont \\u00e9t\\u00e9 entre '));
    strong(p, fmt(d.low)+' et '+fmt(d.high)+'\\u00a0\\u20ac/m\\u00b2'); p.appendChild(document.createTextNode(' (prix m\\u00e9dian : '+fmt(d.median)+'\\u00a0\\u20ac/m\\u00b2).'));
    out.appendChild(p); out.appendChild(cta); out.appendChild(el('p','warn', D.mention));
  }
  f.addEventListener('submit', function(ev){ ev.preventDefault(); show(); });
  f.querySelectorAll('input[name=type]').forEach(function(x){ x.addEventListener('change', function(){ if(!out.hidden) show(); }); });
  if(location.hash.indexOf('#estimer')===0){
    var want=location.hash==='#estimer-maison'?'MAISON':'APPARTEMENT', r=f.querySelector('input[name=type][value='+want+']');
    if(r) r.checked=true; S.scrollIntoView();
  }
})();</script>"""

_EST_WORDS = {"APPARTEMENT": ("Appartement", "un appartement", "appartements vendus"),
              "MAISON": ("Maison", "une maison", "maisons vendues")}


def estimator(zone: dict, prices: dict | None) -> str:
    """Lot 161 — « À quel prix se vendent les biens comme le vôtre ? » : la fourchette (moitié centrale des ventes DVF du
    quartier × surface) est calculée dans la page ; rien n'est envoyé ni enregistré. Sans JavaScript, le formulaire mène
    au parcours « Vendre », qui fait le même calcul. Cible des cartes « Prix du quartier » de Naomy (#estimer)."""
    if not zone or not prices:
        return ""
    kinds = {}
    for kind, (_, one, sold) in _EST_WORDS.items():
        p = prices.get(kind)
        kinds[kind] = None if not p else {
            "count": p["count"], "median": p["median_m2"], "low": p.get("low_m2"), "high": p.get("high_m2"),
            "one": one, "sold": sold, "period": f"entre {immo100.month_label(p['first'])} et {immo100.month_label(p['last'])}"}
    first = next((k for k in _EST_WORDS if immo100.has_range(prices.get(k))), "APPARTEMENT")
    data = {"zone": zone["slug"], "label": zone["label"], "vendre": immo100.url("vendre/"), "kinds": kinds,
            "min": immo100.CALC_SURFACE[0], "max": immo100.CALC_SURFACE[1], "months": immo100.PRICE_MONTHS,
            "mention": immo100.ESTIMATE_MENTION, "cta": "Faire estimer mon bien par 3 agences du quartier"}
    radios = "".join(f'<label><input type="radio" name="type" value="{k}"{" checked" if k == first else ""}><span>{w[0]}</span></label>'
                     for k, w in _EST_WORDS.items())
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (f'<section class="est" id="estimer" aria-labelledby="estimer-titre"><span class="tag">Simulateur gratuit</span>'
            f'<h2 class="d" id="estimer-titre">À quel prix se vendent les biens comme le vôtre à {e(zone["label"])} ?</h2>'
            f'<p>Un ordre de grandeur en 10 secondes, à partir des ventes réelles du quartier.</p>'
            f'<form method="get" action="{e(immo100.url("vendre/"))}"><input type="hidden" name="objectif" value="estimer">'
            f'<input type="hidden" name="zone" value="{e(zone["slug"])}"><fieldset><legend>Type de bien</legend>{radios}</fieldset>'
            f'<label class="surf"><span class="sr">Surface en m²</span><input name="surface" type="number" inputmode="numeric" '
            f'min="{immo100.CALC_SURFACE[0]}" max="{immo100.CALC_SURFACE[1]}" placeholder="65"><i>m²</i></label>'
            f'<button type="submit">Calculer</button></form>'
            f'<div class="est-res" role="status" aria-live="polite" hidden></div>'
            f'<p class="free">Gratuit, sans inscription. Aucune donnée n\'est enregistrée.</p>'
            f'<script type="application/json" id="estimer-data">{payload}</script>{ESTIMATE_SCRIPT}</section>')


def estimate_box(prices: dict | None, kind: str | None, surface, label: str) -> str:
    """Le même résultat, calculé côté serveur, pour le parcours « Vendre » (type et surface déjà donnés)."""
    figures = (prices or {}).get(kind or "")
    words = _EST_WORDS.get(kind or "")
    if not words or not label:
        return ""
    if not immo100.has_range(figures):
        more = f" ({figures['count']} ventes en {immo100.PRICE_MONTHS} mois)" if figures else ""
        return (f'<div class="est-res" style="border:1px solid var(--line)"><p class="sub" style="margin:0">Pas assez de ventes de '
                f'{e(words[2].split()[0])} à {e(label)} pour un ordre de grandeur fiable{more}. Une agence du quartier peut '
                f'estimer votre bien.</p></div>')
    bounds = immo100.price_range(figures, surface)
    if not bounds:
        return ""
    nb = lambda n: immo100.euros(n).replace(" ", "\u00a0")  # noqa: E731
    return (f'<div class="est-res" style="border:1px solid var(--line)"><p class="big d">Entre {nb(bounds[0])} et {nb(bounds[1])}</p>'
            f'<p class="sub">Pour {words[1]} de <b>{immo100.clean_surface(surface)}\u00a0m²</b> à {e(label)} : la moitié des '
            f'{figures["count"]} {words[2]} entre {immo100.month_label(figures["first"])} et {immo100.month_label(figures["last"])} '
            f'l\'ont été entre <b>{nb(figures["low_m2"])[:-2]} et {nb(figures["high_m2"])}/m²</b> (prix médian : '
            f'{nb(figures["median_m2"])}/m²).</p>'
            f'<div class="cta"><a class="go" href="#estimate">Choisir jusqu\'à 3 agences pour l\'estimer</a></div>'
            f'<p class="warn">{e(immo100.ESTIMATE_MENTION)}</p></div>')


def place_page(*, city: str, zone: dict | None, agencies: list[DirectoryAgency], total: int, reachable_count: int,
               page: int, pages: int, zone_counts: dict, prices: dict | None) -> str:
    conf = CITIES[city]
    label = zone["label"] if zone else conf["label"]
    base = immo100.place_url(zone["slug"] if zone else city)
    items = [("Immo100", immo100.url()), (conf["label"], immo100.place_url(city) if zone else None)]
    if zone:
        items.append((zone["label"], None))
    crumb_html, crumb_ld = crumbs(items)
    price_html = ""
    if zone and prices:
        boxes = "".join(
            f'<div class="price"><span class="muted">{kind_label}</span><b class="d">{immo100.euros(p["median_m2"])}/m²</b>'
            f'<span class="note">Prix médian, {p["count"]} ventes de {p["first"].strftime("%m/%Y")} à {p["last"].strftime("%m/%Y")}</span></div>'
            for kind, kind_label in (("APPARTEMENT", "Appartements vendus"), ("MAISON", "Maisons vendues")) if (p := prices.get(kind)))
        price_html = (f'<div class="prices">{boxes}</div><p class="note" style="max-width:640px">Ventes publiées par l\'État '
                      f'(DVF), avec plusieurs mois de retard. Ce n\'est pas une estimation : seule une agence peut estimer votre bien.</p>'
                      f'<p style="margin:10px 0 0"><a style="font-weight:700" href="{e(immo100.url(f"prix-m2/{zone["slug"]}/"))}">'
                      f'Prix au m² à {e(zone["label"])} : pièces, évolution, autres quartiers</a></p>')  # lot 181
    rows = "".join(agency_row(a) for a in agencies)
    rows = f'<div class="rows">{rows}</div>' if rows else '<p class="muted">Aucune agence recensée ici pour le moment.</p>'
    change = "Changer d'arrondissement" if city == "lyon" else "Changer de secteur"
    side = (f'<div><p class="muted" style="margin:6px 0 12px">{e(change)}</p>'
            f'{plan(city, zone_counts, selected=zone["slug"] if zone else None, light=True)}</div>')
    verb = "reçoivent" if reachable_count > 1 else "reçoit"
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page"><div class="place-grid"><div>{crumb_html}
<h1 class="d">Agences immobilières<br>à {e(label)}</h1>
<p class="lead" style="color:var(--text)">{plural(total, 'agence')} recensée{'s' if total > 1 else ''}, dont {reachable_count} {verb} les demandes sur Immo100.</p>
{estimator(zone, prices)}{price_html}</div>{side}</div>
<div class="list-head"><h2 class="d" id="agences">{'Les agences du quartier' if zone else 'Les agences de la ville'}</h2><a href="{e(immo100.url('classement/'))}">Comment cette liste est classée</a></div>
{rows}{pager(base, page, pages)}
<p class="note">Les agences vérifiées d'abord, puis celles qui reçoivent les demandes sur Immo100, puis un ordre qui change chaque jour. Aucune agence ne paie pour être classée devant une autre.</p>
{agency_band(compact=True)}</main></div>"""
    title = f"Agences immobilières à {label}" + (f", page {page}" if page > 1 else "") + " · Immo100"
    return layout(title=title, description=f"Les {total} agences immobilières de {label} : adresses, et contact gratuit "
                                           f"des agences qui reçoivent les demandes sur Immo100.",
                  canonical=base if page == 1 else f"{base}?page={page}", body=body, jsonld=[crumb_ld],
                  prev_url=(base if page == 2 else f"{base}?page={page - 1}") if page > 1 else None,
                  next_url=f"{base}?page={page + 1}" if page < pages else None)


def bob_block(key: str) -> str:
    """Lot 175 (29/12, maquette « Lot V ») — « Discuter avec Bob » sur la fiche vérifiée d'une agence qui a le canal Site :
    la même fenêtre que sur son site, ouverte seulement par ce bouton (pas de bulle sur Immo100)."""
    return ('<div class="bobbox"><div class="bobhead"><span class="bobav" aria-hidden="true">B</span><div><b>Discuter avec Bob</b>'
            "<span>L'assistant IA de l'agence · réponse immédiate</span></div></div>"
            "<p>Il répond sur les biens de l'agence et fixe une visite avec vous, à toute heure. Un conseiller prend le relais si besoin.</p>"
            '<button type="button" class="btn leaf" data-bob-open>Discuter avec Bob</button></div>'
            "<div class=\"or\"><span>ou écrivez à l'agence</span></div>"
            f'<script src="/espace/api/v1/site/bob.js" data-agence="{e(key)}" data-mode="bouton" data-source="immo100" defer></script>')


def _request_panel(agency: DirectoryAgency, listing: dict | None = None, src: str = "", bob_key: str | None = None) -> str:
    chosen = "LOCATION" if listing and listing["price"].endswith("/ mois") else "ACHAT"
    pills = "".join(f'<label><input type="radio" name="project" value="{k}"{" checked" if k == chosen else ""}>'
                    f'<span>{e(v.split(" (")[0])}</span></label>' for k, v in immo100.PROJECTS.items())
    prefill = f"Je souhaite visiter ce bien : {listing['title']}, {listing['price']}." if listing else ""
    about = (f'<p class="msg ok" style="margin:0 0 14px">Bien choisi : <strong>{e(listing["title"])}</strong>, {e(listing["price"])}</p>'
             if listing else "")
    return f"""<aside class="panel" aria-labelledby="ask-title">
<p class="state"><i></i>Reçoit les demandes sur Immo100</p>{bob_block(bob_key) if bob_key else ""}
<h2 class="d" id="ask-title">Écrire à cette agence</h2>
<p class="muted" style="margin:0 0 16px">Votre demande lui est transmise par e-mail. Elle vous répond directement.</p>
{about}<form id="ask" novalidate>{f'<input type="hidden" name="src" value="{e(src)}">' if src else ""}
<fieldset class="pills"><legend>Votre projet</legend>{pills}</fieldset>
<label class="field">Votre demande<textarea name="message" maxlength="1500" required placeholder="Par exemple : un T3 à acheter dans le quartier">{e(prefill)}</textarea></label>
<label class="field">Votre prénom (facultatif)<input name="name" maxlength="80" autocomplete="given-name"></label>
<div class="two"><label class="field">Votre e-mail<input name="email" type="email" maxlength="255" autocomplete="email"></label>
<label class="field">Ou votre téléphone<input name="phone" type="tel" maxlength="20" autocomplete="tel" placeholder="06 00 00 00 00"></label></div>
<label class="check"><input type="checkbox" name="consent" required><span>J'accepte que mes coordonnées soient transmises à {e(agency.name)}, pour cette demande seulement.</span></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn leaf" type="submit">Envoyer ma demande</button>
<div id="ask-msg" class="msg" role="status" hidden></div>
</form>
<p class="note" style="margin:12px 0 0">Vos coordonnées sont effacées après 6 mois. Une agence qui n'a pas encore revendiqué sa fiche reçoit au plus une demande d'achat ou de location par mois via Immo100.</p>
</aside>"""


def _near_list(near: list) -> str:
    return "".join(f'<a href="{e(immo100.agency_url(a))}"><span><b class="d">{e(a.name)}</b><span>{e(a.address or "")}</span></span>'
                   f'<span>{e(d or "")}</span></a>' for a, d in near)


def _unreachable_panel(near: list) -> str:
    items = _near_list(near)
    near_html = (f'<p class="muted" style="margin:0">Ces agences proches reçoivent les demandes sur Immo100 :</p><div class="near">{items}</div>'
                 if items else '<p class="muted" style="margin:0">Aucune agence proche ne reçoit encore les demandes sur Immo100.</p>')
    return (f'<aside class="panel"><p class="state off"><i></i>Pas encore joignable</p>'
            f'<h2 class="d">Cette agence n\'est pas encore joignable via Immo100</h2>'
            f'<p class="muted" style="margin:0 0 14px">Vous pouvez la contacter par ses moyens habituels.</p>{near_html}</aside>')


GOOD_FAITH = "Je déclare de bonne foi que les informations de ce signalement sont exactes et complètes."


def _claim_forms() -> str:
    kinds = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in immo100.REPORT_KINDS.items() if k != "CLAIM")
    return f"""<div class="forms">
<p style="margin:10px 0 0"><button type="button" class="linkbtn" data-open="report">Signaler une erreur ou demander le retrait</button></p>
<form id="report" hidden novalidate>
<label class="field">Votre demande<select name="kind">{kinds}</select></label>
<div class="illegal" hidden><label class="field">Votre nom<input name="name" maxlength="120" autocomplete="name"></label></div>
<label class="field">Votre e-mail<input name="email" type="email" maxlength="255" required autocomplete="email"></label>
<label class="field"><span class="why-default">Précisions</span><span class="illegal" hidden>Pourquoi ce contenu est-il illicite ?</span><textarea name="message" maxlength="2000"></textarea></label>
<div class="illegal" hidden><label class="check"><input type="checkbox" name="good_faith"><span>{e(GOOD_FAITH)}</span></label></div>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn pine" type="submit">Envoyer</button><div class="msg" role="status" hidden></div></form></div>"""


SCRIPT = """<script>
(function(){
  var API = %(api)s, SLUG = %(slug)s;
  function show(box, ok, text){ box.hidden = false; box.className = 'msg ' + (ok ? 'ok' : 'err'); box.textContent = text; }
  function data(form){ var o = {}; new FormData(form).forEach(function(v, k){ o[k] = v; });
    form.querySelectorAll('input[type=checkbox]').forEach(function(c){ o[c.name] = c.checked; }); return o; }
  function send(form, path, box, done){
    form.addEventListener('submit', function(ev){
      ev.preventDefault();
      var b = form.querySelector('button[type=submit]'); b.disabled = true;
      fetch(API + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.assign({agency: SLUG}, data(form)))})
        .then(function(r){ return r.json().catch(function(){ return {}; }).then(function(j){ return {ok: r.ok, j: j}; }); })
        .then(function(res){
          var d = res.j.detail || {};
          if (!res.ok) { show(box, false, d.message || 'Envoi impossible. Réessayez dans un instant.'); b.disabled = false;
            var f = d.field && form.querySelector('[name=' + d.field + ']'); if (f) f.focus(); return; }
          show(box, true, res.j.message); if (done) done(res.j);
        })
        .catch(function(){ show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); b.disabled = false; });
    });
  }
  var ask = document.getElementById('ask');
  if (ask) send(ask, 'demandes', document.getElementById('ask-msg'), function(j){
    ask.querySelectorAll('input,textarea,select,button').forEach(function(f){ f.disabled = true; });
    if (j.nearby_html) { var s = document.createElement('div'); s.innerHTML = j.nearby_html; ask.parentNode.appendChild(s); }
  });
  ['report'].forEach(function(id){
    var f = document.getElementById(id); if (!f) return;
    var kind = f.querySelector('[name=kind]');
    if (kind) kind.addEventListener('change', function(){  // lot 169 : contenu illicite (DSA) — nom et bonne foi
      var on = kind.value === 'ILLEGAL';
      f.querySelectorAll('.illegal').forEach(function(x){ x.hidden = !on; });
      f.querySelectorAll('.why-default').forEach(function(x){ x.hidden = on; });
    });
    send(f, 'signalements', f.querySelector('.msg'), function(){ f.querySelectorAll('input,textarea,select,button').forEach(function(x){ x.disabled = true; }); });
  });
  document.querySelectorAll('[data-open]').forEach(function(btn){
    btn.setAttribute('aria-expanded', 'false');
    btn.addEventListener('click', function(){ var f = document.getElementById(btn.getAttribute('data-open'));
      f.hidden = !f.hidden; btn.setAttribute('aria-expanded', String(!f.hidden));
      if (!f.hidden) { var x = f.querySelector('input:not([type=hidden]),select'); if (x) x.focus(); } });
  });
})();
</script>"""


def nearby_html(near: list) -> str:
    items = _near_list(near)
    return (f'<div style="margin-top:16px"><p class="muted" style="margin:0">Agences proches qui reçoivent les demandes :</p>'
            f'<div class="near">{items}</div></div>') if items else ""


BADGE = ('<p class="badge"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
         '<circle cx="12" cy="12" r="10" fill="#0A4F45"/><path d="m7.5 12.3 3 3 6-6.3" stroke="#fff" stroke-width="2.2" '
         'stroke-linecap="round" stroke-linejoin="round"/></svg>Agence vérifiée</p>')


def _listing_cards(listings: list[dict]) -> str:
    if not listings:
        return ""
    cards = "".join(
        f'<article class="card"><div class="ph">{f"""<img src="{e(item["image"])}" alt="" loading="lazy">""" if item.get("image") else "Photo à venir"}</div>'
        f'<div class="t"><b class="d">{e(item["price"])}</b><span>{e(item["title"])}</span></div></article>'
        for item in listings)
    return f'<section class="listings" aria-labelledby="ads-title"><h2 class="d" id="ads-title">Dernières annonces</h2><div class="cards">{cards}</div></section>'


def agency_page(agency: DirectoryAgency, near: list, updated: str | None, listings: list[dict] | None = None,
                listing: dict | None = None, src: str = "", bob_key: str | None = None) -> str:
    zone = all_zones().get(agency.zone or "")
    conf = CITIES.get(agency.city, {})
    items = [("Immo100", immo100.url())]
    if conf:
        items.append((conf["label"], immo100.place_url(agency.city)))
    if zone:
        items.append((zone["label"], immo100.place_url(zone["slug"])))
    items.append((agency.name, None))
    crumb_html, crumb_ld = crumbs(items)
    place = zone["label"] if zone else (agency.commune or "")
    since = f", depuis {agency.created_on.year}" if agency.created_on else ""
    address = ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()]))
    is_verified = immo100.verified(agency)
    facts = [("Raison sociale", agency.legal_name), ("Adresse", address), ("SIREN", agency.siren),
             ("Activité", "Agences immobilières"), ("Créée en", agency.created_on.year if agency.created_on else None)]
    if is_verified:
        facts[2:2] = [("Horaires", agency.hours), ("Téléphone", immo100.phone_label(agency.public_phone)),
                      ("Site", immo100.site_label(agency.public_website))]
    facts_html = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in facts if v)
    source = f"Données Sirene (Insee){', mises à jour le ' + updated if updated else ''}."
    bob_key = bob_key if is_verified else None  # lot 175 : jamais sur une fiche non vérifiée (ni bouton grisé)
    panel = _request_panel(agency, listing, src, bob_key) if immo100.reachable(agency) else _unreachable_panel(near)
    if is_verified:
        logo = f'<img src="{e(immo100.media_url(agency.logo_url))}" alt="Logo de {e(agency.name)}">' if agency.logo_url else ""
        contact = []
        if agency.public_phone:
            contact.append(f'<a class="btn pine" href="tel:{e(agency.public_phone)}">Appeler l\'agence</a>')
        if agency.public_website:
            contact.append(f'<a class="btn line" href="{e(agency.public_website)}" rel="noopener nofollow" target="_blank">Site de l\'agence</a>')
        cover = (f'<figure class="cover"><img src="{e(immo100.media_url(agency.photo_url))}" alt="L\'agence {e(agency.name)}"></figure>'
                 if agency.photo_url else "")
        about = f'<p class="about">{e(agency.description)}</p>' if agency.description else ""
        intro = (f'{BADGE}<div class="idline">{logo}<div><h1 class="d">{e(agency.name)}</h1>'
                 f'<p class="muted" style="margin:8px 0 0;font-size:18px">Agence immobilière à {e(place)}{e(since)}</p></div></div>'
                 f'{cover}{about}<div class="contact-line">{"".join(contact)}</div><dl class="register">{facts_html}</dl>'
                 f'{_listing_cards(listings or [])}')
        claim = ""
        source_note = f'<p class="note" style="margin:12px 0 0">Fiche complétée par l\'agence. {e(source)}</p>'
    else:
        intro = (f'<h1 class="d">{e(agency.name)}</h1><p class="lead" style="color:var(--text)">Agence immobilière à '
                 f'{e(place)}{e(since)}. Fiche non revendiquée : cette agence n\'a pas encore complété sa fiche.</p>'
                 f'<dl class="register">{facts_html}</dl>')
        source_note = (f'<p class="note" style="margin:12px 0 0">{e(source)} Aucune annonce, aucun numéro ni horaire n\'est '
                       f'affiché tant que l\'agence n\'a pas revendiqué sa fiche.</p>')
        claim = (f'<section class="claim" aria-labelledby="claim-title"><div><h2 class="d" id="claim-title">Vous êtes cette agence ?</h2>'
                 f'<p>Revendiquez votre fiche gratuitement : ajoutez votre logo, vos horaires et vos annonces, et recevez les '
                 f'demandes de vos clients. Vous pourrez aussi y ajouter Bob, votre assistant IA.</p></div><a class="btn pine" href="{e(immo100.claim_url(agency))}">C\'est mon agence</a></section>')
    test_band = ('<div style="background:#FFF4D6;border-bottom:1px solid #F0DCA0;padding:10px 16px;text-align:center;'
                 'font-size:14px;color:#1d2a25"><b>Fiche de test.</b> Cette agence n\'existe pas : elle sert à tester '
                 'Immo100 avant son lancement.</div>') if immo100.is_test(agency) else ""  # lot 179
    prices_link = (f'<p style="margin:14px 0 0"><a style="font-weight:700" href="{e(immo100.url(f"prix-m2/{zone["slug"]}/"))}">'
                   f'Prix au m² à {e(zone["label"])}</a></p>') if zone else ""  # lot 181 : maillage vers les prix
    body = f"""{test_band}<div class="wrap">{header()}<main id="contenu" class="page"><div class="fiche-grid"><div>{crumb_html}
{intro}{source_note}{prices_link}{claim}{_claim_forms()}</div>{panel}</div></main></div>"""
    script = SCRIPT % {"api": json.dumps(immo100.api_url()), "slug": json.dumps(agency.slug)}
    postal = {"@type": "PostalAddress", "streetAddress": agency.address or "", "postalCode": agency.postal_code or "",
              "addressLocality": agency.commune or "", "addressCountry": "FR"}
    ld = {"@context": "https://schema.org", "@type": "RealEstateAgent", "name": agency.name,
          "url": immo100.agency_url(agency), "address": postal}
    if is_verified:
        if agency.public_phone:
            ld["telephone"] = agency.public_phone
        if agency.logo_url:
            ld["logo"] = immo100.media_url(agency.logo_url)
        if agency.public_website:
            ld["sameAs"] = [agency.public_website]
    return layout(title=f"{agency.name}, agence immobilière à {place} · Immo100",
                  description=(agency.description[:150] if is_verified and agency.description else
                               f"{agency.name}, agence immobilière à {place} : adresse, informations et contact. "
                               f"Fiche de l'annuaire Immo100."),
                  canonical=immo100.agency_url(agency), body=body + script,
                  jsonld=[] if immo100.is_test(agency) else [ld, crumb_ld],
                  robots="noindex,nofollow" if immo100.is_test(agency) else "index,follow")  # lot 179


ROLE_OPTIONS = "".join(f'<option>{e(r)}</option>' for r in (
    "Gérant ou gérante", "Directeur ou directrice d'agence", "Négociateur ou négociatrice", "Assistant ou assistante", "Autre"))

CLAIM_SCRIPT = """<script>
(function(){
  var API = %(api)s, SLUG = %(slug)s, TOKEN = null, METHOD = null;
  var steps = document.querySelectorAll('.steps li');
  function go(n){ ['step1','step2','step3','done'].forEach(function(id, i){ document.getElementById(id).hidden = i !== n; });
    steps.forEach(function(li, i){ li.classList.toggle('done', i < n); if (i === n) li.setAttribute('aria-current','step'); else li.removeAttribute('aria-current'); });
    var h = document.querySelector('#' + ['step1','step2','step3','done'][n] + ' h2'); if (h) { h.setAttribute('tabindex','-1'); h.focus(); } }
  function show(box, ok, text){ box.hidden = false; box.className = 'msg ' + (ok ? 'ok' : 'err'); box.textContent = text; }
  function call(path, opts){ return fetch(API + path, opts).then(function(r){ return r.json().catch(function(){ return {}; })
      .then(function(j){ return {ok: r.ok, j: j}; }); }); }
  function fail(form, box, res){ var d = res.j.detail || {}; show(box, false, d.message || 'Envoi impossible. Réessayez dans un instant.');
    var f = d.field && form.querySelector('[name=' + d.field + ']'); if (f) f.focus(); }
  function json(o){ return {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(o)}; }
  var s1 = document.getElementById('step1');
  s1.addEventListener('submit', function(ev){ ev.preventDefault(); var b = s1.querySelector('button[type=submit]'), box = s1.querySelector('.msg');
    var o = {agency: SLUG}; new FormData(s1).forEach(function(v, k){ o[k] = v; }); o.consent = s1.querySelector('[name=consent]').checked;
    b.disabled = true;
    call('revendications', json(o)).then(function(res){ b.disabled = false; if (!res.ok) return fail(s1, box, res);
      TOKEN = res.j.token; box.hidden = true; renderMethods(res.j.methods); go(1); })
      .catch(function(){ b.disabled = false; show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); }); });
  var LABELS = {AGENCY_EMAIL: ['Un code par e-mail à l\u2019adresse de l\u2019agence', 'Envoyé à '],
                DOMAIN_EMAIL: ['Un code à votre e-mail professionnel', 'Votre adresse est sur le domaine de l\u2019agence : '],
                DOCUMENT: ['Carte professionnelle ou extrait K-bis', 'Vérifié par l\u2019équipe Immo100 sous 48 heures ouvrées.']};
  function renderMethods(list){ var box = document.getElementById('methods'); box.innerHTML = '';
    list.forEach(function(m, i){ var l = document.createElement('label'); l.className = 'method';
      var input = document.createElement('input'); input.type = 'radio'; input.name = 'method'; input.value = m.code; if (i === 0) input.checked = true;
      var b = document.createElement('b'); b.textContent = LABELS[m.code][0];
      var sp = document.createElement('span'); sp.textContent = LABELS[m.code][1] + (m.target || '');
      l.appendChild(input); l.appendChild(b); l.appendChild(sp);
      if (m.immediate) { var em = document.createElement('em'); em.textContent = 'Immédiat'; l.appendChild(em); }
      box.appendChild(l); });
    if (list.length === 1 && list[0].code === 'DOCUMENT' && document.getElementById('taken')) document.getElementById('taken').hidden = false;
    sync(); }
  function sync(){ var c = document.querySelector('[name=method]:checked'); METHOD = c ? c.value : null;
    document.getElementById('doc').hidden = METHOD !== 'DOCUMENT';
    document.getElementById('send-code').hidden = METHOD === 'DOCUMENT'; }
  document.getElementById('methods').addEventListener('change', sync);
  var s2 = document.getElementById('step2');
  function sendCode(box, btn){ btn.disabled = true;
    return call('revendications/' + TOKEN + '/code', json({method: METHOD})).then(function(res){ btn.disabled = false;
      if (!res.ok) { show(box, false, (res.j.detail || {}).message || 'Envoi impossible.'); return; }
      document.getElementById('sent-to').textContent = res.j.target; box.hidden = true; go(2); })
      .catch(function(){ btn.disabled = false; show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); }); }
  document.getElementById('send-code').addEventListener('click', function(){ sendCode(s2.querySelector('.msg'), this); });
  document.getElementById('send-doc').addEventListener('click', function(){ var btn = this, box = s2.querySelector('.msg');
    var f = s2.querySelector('[name=file]').files[0]; if (!f) { show(box, false, 'Ajoutez votre document.'); return; }
    var fd = new FormData(); fd.append('file', f); fd.append('doc_type', s2.querySelector('[name=doc_type]').value);
    btn.disabled = true;
    call('revendications/' + TOKEN + '/justificatif', {method: 'POST', body: fd}).then(function(res){ btn.disabled = false;
      if (!res.ok) return fail(s2, box, res);
      document.getElementById('done-title').textContent = 'Merci, votre document est bien reçu.';
      document.getElementById('done-text').textContent = res.j.message; go(3); })
      .catch(function(){ btn.disabled = false; show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); }); });
  var s3 = document.getElementById('step3');
  s3.addEventListener('submit', function(ev){ ev.preventDefault(); var b = s3.querySelector('button[type=submit]'), box = s3.querySelector('.msg');
    b.disabled = true;
    call('revendications/' + TOKEN + '/verifier', json({code: s3.querySelector('[name=code]').value, password: s3.querySelector('[name=password]').value}))
      .then(function(res){ if (!res.ok) { b.disabled = false; return fail(s3, box, res); }
        show(box, true, 'C\u2019est fait : ' + res.j.agency + ' est vérifiée. Ouverture de votre espace…');
        window.location.href = res.j.url; })
      .catch(function(){ b.disabled = false; show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); }); });
  document.getElementById('resend').addEventListener('click', function(){ sendCode(s3.querySelector('.msg'), this); });
  document.getElementById('other').addEventListener('click', function(){ go(1); });
})();
</script>"""


def claim_page(agency: DirectoryAgency) -> str:
    """Lot 141 — « C'est mon agence » en 3 étapes ; le compte est créé en arrière-plan à la fin."""
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), (agency.name, immo100.agency_url(agency)),
                                   ("Revendiquer la fiche", None)])
    address = ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()]))
    taken = immo100.verified(agency)
    taken_note = ('<p class="msg err" id="taken">Cette fiche est déjà gérée par une personne de l\'agence. Envoyez un '
                  'justificatif : l\'équipe Immo100 vérifie et vous répond par e-mail.</p>' if taken else "")
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<div class="place-grid"><div>
<h1 class="d">Revendiquer votre fiche</h1>
<p class="lead" style="color:var(--text)"><strong>{e(agency.name)}</strong><br>{e(address)}{f" · SIREN {e(agency.siren)}" if agency.siren else ""}</p>
<ol class="steps" aria-label="Étapes"><li aria-current="step"><b>1</b>Vous</li><li><b>2</b>Vérification</li><li><b>3</b>Code et compte</li></ol>

<form id="step1" class="claim-card" novalidate>
<h2 class="d">Qui êtes-vous ?</h2>
<p class="muted" style="margin:0 0 18px">Gratuit. Vous pourrez ensuite ajouter votre logo, vos horaires et vos annonces, et recevoir les demandes de vos clients.</p>
<div class="two"><label class="field">Prénom<input name="first_name" maxlength="60" required autocomplete="given-name"></label>
<label class="field">Nom<input name="last_name" maxlength="60" required autocomplete="family-name"></label></div>
<label class="field">Votre fonction<select name="role">{ROLE_OPTIONS}</select></label>
<label class="field">E-mail professionnel<input name="email" type="email" maxlength="255" required autocomplete="email"></label>
<label class="field">Téléphone (facultatif)<input name="phone" type="tel" maxlength="20" autocomplete="tel" placeholder="06 00 00 00 00"></label>
<label class="check"><input type="checkbox" name="consent" required><span>Je certifie représenter cette agence et j'accepte les <a href="{e(immo100.url('cgu/'))}" target="_blank" rel="noopener">conditions d'utilisation d'Immo100</a> (partie « Agences ») et, pour l'espace agence, les <a href="https://agenc-ai.com/legal/cgu.html" target="_blank" rel="noopener">conditions générales d'AgenC'AI</a>.</span></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn pine" type="submit">Continuer</button><div class="msg" role="status" hidden></div>
</form>

<div id="step2" class="claim-card" hidden>
<h2 class="d">Prouvez que vous êtes l'agence</h2>
<p class="muted" style="margin:0 0 18px">Choisissez une méthode. Les méthodes par code sont immédiates.</p>
{taken_note}<div id="methods" role="radiogroup" aria-label="Méthode de vérification"></div>
<button class="btn pine" type="button" id="send-code">Recevoir le code</button>
<div id="doc" hidden>
<label class="field">Type de document<select name="doc_type"><option value="CARTE_PRO">Carte professionnelle (CPI)</option><option value="KBIS">Extrait K-bis de moins de 3 mois</option></select></label>
<label class="field">Document (PDF, JPEG ou PNG, 8 Mo au plus)<input name="file" type="file" accept="application/pdf,image/jpeg,image/png"></label>
<p class="note">Ces justificatifs servent uniquement à vérifier l'agence. Ils sont effacés 30 jours après la décision.</p>
<button class="btn pine" type="button" id="send-doc">Envoyer le document</button></div>
<div class="msg" role="status" hidden></div>
</div>

<form id="step3" class="claim-card" hidden novalidate>
<h2 class="d">Saisissez le code</h2>
<p class="muted" style="margin:0 0 18px">Envoyé à <strong id="sent-to"></strong>. Il est valable 30 minutes.</p>
<label class="field">Code à 6 chiffres<input class="code-input" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required></label>
<label class="field">Choisissez votre mot de passe (10 caractères au moins)<input name="password" type="password" minlength="10" maxlength="128" required autocomplete="new-password"></label>
<button class="btn pine" type="submit">Valider et créer mon espace</button>
<p style="margin:12px 0 0;display:flex;gap:18px;flex-wrap:wrap"><button type="button" class="linkbtn" id="resend">Renvoyer le code</button><button type="button" class="linkbtn" id="other">Choisir une autre méthode</button></p>
<div class="msg" role="status" hidden></div>
</form>

<div id="done" class="claim-card" hidden><h2 class="d" id="done-title"></h2><p id="done-text" style="margin:0"></p>
<p style="margin:20px 0 0"><a class="btn line" href="{e(immo100.agency_url(agency))}">Retour à la fiche</a></p></div>
</div>
<aside class="side-note"><h3 class="d">Une fois le code validé</h3>
<p>{e(agency.name)} affiche le badge « Agence vérifiée ». Vous arrivez directement dans votre espace pour ajouter votre logo, vos horaires et vos annonces.</p>
<p>Les demandes de vos clients arrivent par e-mail. La fiche est gratuite.</p>
<p class="note" style="margin:0">Vos coordonnées servent à vérifier l'agence et à ouvrir votre espace. Une demande non terminée est effacée après 7 jours.</p></aside>
</div></main></div>"""
    script = CLAIM_SCRIPT % {"api": json.dumps(immo100.api_url()), "slug": json.dumps(agency.slug)}
    return layout(title=f"Revendiquer la fiche de {agency.name} · Immo100",
                  description=f"Vous êtes {agency.name} ? Revendiquez gratuitement votre fiche Immo100.",
                  canonical=immo100.claim_url(agency), body=body + script, jsonld=[crumb_ld], robots="noindex,follow")


def search_page(query: str, results: list[DirectoryAgency]) -> str:
    rows = "".join(agency_row(a) for a in results)
    if rows:
        found = (f'<div class="list-head"><h2 class="d">{plural(len(results), "agence trouvée")}</h2></div>'
                 f'<div class="rows">{rows}</div>')
    elif query:
        found = (f'<p class="lead" style="color:var(--text)">Aucune agence ni aucun quartier ne correspond à « {e(query)} ». '
                 f'Essayez un nom de quartier (Croix-Rousse, Part-Dieu…), un arrondissement (Lyon 3e) ou un code postal.</p>')
    else:
        found = ""
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">
<h1 class="d">Rechercher une agence</h1>{search_form(query, light=True)}{found}</main></div>"""
    return layout(title=f"Recherche : {query} · Immo100" if query else "Rechercher une agence · Immo100",
                  description="Recherchez une agence immobilière par ville, quartier ou nom.",
                  canonical=immo100.url("recherche/"), body=body, robots="noindex,follow")


PRO_CSS = """<style>
.pro-hero{display:grid;grid-template-columns:minmax(0,.95fr) minmax(0,1.05fr);gap:clamp(32px,5vw,64px);align-items:center;padding-top:40px}
@media(max-width:980px){.pro-hero{grid-template-columns:1fr}}
.pro-kicker{display:inline-block;background:#14473A;color:#9FD9B8;border-radius:999px;padding:6px 14px;font-size:14px;font-weight:600}
.pro-hero h1{font-size:clamp(40px,5.4vw,64px);margin:18px 0 0;max-width:15ch}
.pro-find{background:#fff;border-radius:16px;padding:6px;margin-top:26px;max-width:600px;position:relative}
.pro-find .find{display:flex;gap:8px}.pro-find input{flex:1;font:inherit;border:0;padding:12px 14px;border-radius:10px;min-width:0;color:var(--ink)}
.pro-find button{font:inherit;font-weight:700;border:0;border-radius:12px;background:var(--leaf);color:var(--leaf-ink);padding:0 20px;min-height:48px;cursor:pointer}
.pro-find .suggest{color:var(--ink)}
.pro-small{font-size:13.5px;color:#9FD9B8;margin:12px 0 0}
.pro-laptop{margin:0}.pro-laptop .screen{background:#0E1714;border-radius:16px 16px 0 0;padding:12px 12px 14px;box-shadow:0 30px 60px rgba(0,0,0,.35)}
.pro-laptop .screen i{display:block;width:6px;height:6px;border-radius:50%;background:#2A3833;margin:0 auto 8px}
.pro-laptop img{display:block;width:100%;height:auto;border-radius:4px;aspect-ratio:16/10;background:var(--paper)}
.pro-laptop .base{height:14px;margin:0 -5%;background:linear-gradient(#C9D3CE,#9FAEA7);border-radius:0 0 14px 14px;position:relative}
.pro-laptop .base:before{content:"";position:absolute;left:42%;right:42%;top:0;height:5px;background:#8E9C96;border-radius:0 0 6px 6px}
.pro-laptop figcaption{font-size:13px;color:var(--mint);margin-top:14px;text-align:center}
.pro-card{background:#fff;color:var(--ink);border-radius:20px;padding:22px 24px;box-shadow:0 20px 50px rgba(0,0,0,.25)}
.pro-card .kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:16px 0}.pro-card .kpis div{background:var(--paper);border-radius:10px;padding:10px}
.pro-card .kpis b{font-size:22px;display:block}.pro-card .kpis span{font-size:12px;color:var(--stone)}
.pro-card .ok{color:var(--pine);font-weight:700;font-size:13.5px}.pro-card .note{border-top:1px solid var(--line);padding-top:12px;margin:0}
.pro-yours{background:var(--leaf);color:var(--leaf-ink);border-radius:18px;padding:20px 22px;margin-top:26px;max-width:640px}
.pro-yours b{font-size:20px}.pro-yours p{margin:6px 0 14px}.pro-yours .btn{background:var(--pine);color:#fff;padding:0 22px}
.pro-sec{padding-top:72px}.pro-sec>h2{font-size:clamp(30px,3.4vw,42px);margin:0 0 8px;font-weight:800;line-height:1.05}
.pro-sec>p.sub{color:var(--stone);font-size:17px;margin:0 0 26px;max-width:70ch}
.pro-stepsgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;align-items:stretch}
@media(max-width:900px){.pro-stepsgrid{grid-template-columns:1fr}}
.pro-step{background:#fff;border:1px solid var(--line);border-radius:20px;padding:26px 26px 18px;display:flex;flex-direction:column}
.pro-step.star{background:var(--pine);color:#fff;border-color:var(--pine)}
.pro-step .phead{display:flex;justify-content:space-between;align-items:center}
.pro-step i{width:48px;height:48px;border-radius:13px;background:var(--mist);display:flex;align-items:center;justify-content:center}
.pro-step.star i{background:#14473A}
.pro-step .who{background:var(--mist);color:var(--pine);border-radius:999px;padding:5px 12px;font-size:13px;font-weight:700}
.pro-step.star .who{background:#14473A;color:#9FD9B8}
.pro-step .n{font-size:13.5px;color:var(--stone);margin:18px 0 2px;font-weight:600}.pro-step.star .n{color:var(--mint)}
.pro-step h3{font-size:28px;margin:0 0 16px;line-height:1.1}
.pro-step ul{list-style:none;margin:0 0 16px;padding:0;flex:1}.pro-step li{display:flex;gap:10px;margin:0 0 10px;line-height:1.45}
.pro-step li:before{content:"✓";color:var(--pine);font-weight:700}.pro-step.star li:before{color:var(--leaf)}
.pro-step .foot{border-top:1px solid var(--line);padding-top:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.pro-step.star .foot{border-color:#2A6B5E}
.pro-step .more{font:inherit;font-size:14.5px;font-weight:700;background:none;border:0;padding:6px 0;color:var(--pine);cursor:pointer}
.pro-step.star .more{color:var(--leaf)}.pro-step .more:after{content:" ▾"}.pro-step .more[aria-expanded="true"]:after{content:" ▴"}
.pro-step .offer{font-size:14px;color:var(--mint)}
.pro-detail{background:#fff;border:1px solid var(--line);border-top:3px solid var(--pine);border-radius:0 0 18px 18px;padding:24px 28px;margin-top:-4px}
.pro-detail h3{font-size:20px;margin:0 0 4px}.pro-detail .sub{color:var(--stone);font-size:14px;margin:0 0 14px}
.pro-detail .cols{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:24px}@media(max-width:900px){.pro-detail .cols{grid-template-columns:1fr 1fr}}
@media(max-width:560px){.pro-detail .cols{grid-template-columns:1fr}}
.pro-detail ul{margin:8px 0 0;padding-left:18px;color:var(--stone);font-size:14.5px;line-height:1.55}
.pro-detail .note{margin:16px 0 0;font-size:14px;color:var(--stone)}
.pro-moment{padding-top:72px;display:grid;grid-template-columns:minmax(0,330px) 1fr;gap:40px;align-items:center}
@media(max-width:900px){.pro-moment{grid-template-columns:1fr;gap:20px}}
.pro-moment .k{color:var(--pine);font-weight:700;font-size:14px}.pro-moment h2{font-size:clamp(28px,3vw,34px);line-height:1.1;margin:6px 0 10px;font-weight:800}
.pro-moment p.ex{margin:0;color:var(--stone)}
.pro-moment .t{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}@media(max-width:700px){.pro-moment .t{grid-template-columns:1fr}}
.pro-moment .t div{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px}.pro-moment .t b{font-size:22px;color:var(--pine)}
.pro-moment .t p{margin:8px 0 0;font-size:15px}
.pro-two{display:grid;grid-template-columns:1fr 1fr;gap:56px}@media(max-width:900px){.pro-two{grid-template-columns:1fr;gap:40px}}
.pro-steps div{display:flex;gap:16px;margin:0 0 18px}.pro-steps b.n{flex:none;width:40px;height:40px;border-radius:12px;background:var(--pine);color:var(--leaf);display:flex;align-items:center;justify-content:center;font-size:20px}
.pro-steps p{margin:4px 0 0;color:var(--stone)}
.pro-faq div{border-top:1px solid var(--line);padding:18px 0}.pro-faq p{margin:6px 0 0;color:var(--stone)}
.pro-end{margin:72px 0 0;background:var(--mist);border-radius:24px;padding:clamp(24px,4vw,40px);display:flex;align-items:center;gap:32px;flex-wrap:wrap}
.pro-end h2{font-size:clamp(26px,3vw,34px);margin:0 0 6px;font-weight:800}.pro-end p{margin:0;color:var(--stone)}
.pro-end .btn,.pro-steps .btn{background:var(--pine);color:#fff;padding:0 24px}
</style>"""

_PRO_ICONS = {
    "pin": '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "bob": '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
    "meg": '<path d="M3 11v2a1 1 0 0 0 1 1h2l5 4V6L6 10H4a1 1 0 0 0-1 1z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
}
# Lot 172 (28/12, maquette « Lot S » validée par Thérèse) — les outils d'Immo100 en trois étapes, chacune seule possible.
# (clé, étiquette, icône, titre, 3 bénéfices, offre, mise en avant, titre du détail, sous-titre, colonnes, note)
PRO_STEPS = [
    ("trouvee", "Gratuit", "pin", "Être trouvée",
     ["Une fiche vérifiée, en tête de votre quartier, sans payer", "Les demandes des acheteurs, des locataires et des vendeurs",
      "Un kit QR pour votre vitrine et vos cartes de visite"], "", False,
     "Avec votre fiche vérifiée : ce qui est inclus", "Gratuit, sans engagement, sans commission sur vos ventes ou vos locations.",
     [("Visibilité", ["En tête des listes de votre quartier et de votre ville", "Badge « Agence vérifiée », logo, photo, horaires",
                      "Vos biens sur votre fiche et dans la recherche"]),
      ("Demandes", ["Toutes les demandes d'acheteurs et de locataires, sans limite", "Les vendeurs qui demandent une estimation",
                    "Le client vous écrit directement, sans intermédiaire"]),
      ("Outils", ["Kit QR : affiches A4 et A3, autocollant, carte de visite", "Affiche de chaque bien avec ses mentions obligatoires",
                  "Bouton WhatsApp pour votre site, badge, signature e-mail"]),
      ("Vos chiffres", ["Vues de la fiche et demandes, mois par mois", "D'où viennent vos visiteurs, chaque mois par e-mail",
                        "Prix au m² de votre quartier, à partir des ventes réelles"])],
     "Sans revendication, une fiche passe après les agences vérifiées, reçoit une demande par mois au plus, et jamais les vendeurs."),
    ("bob", "Avec Bob", "bob", "Ne plus rater un client",
     ["Bob répond sur WhatsApp, à toute heure", "Bob décroche quand vous êtes en visite",
      "Chaque matin : qui rappeler, quel mandat relancer"], "10 conversations offertes", True,
     "Avec Bob : ce qui est inclus", "Bob multicanal : WhatsApp et téléphone ensemble, ou un seul canal.",
     [("Sur WhatsApp", ["Répond à toute heure sur votre numéro", "Envoie les photos de vos biens", "Fixe les visites dans votre agenda",
                        "Passe la main à un conseiller"]),
      ("Au téléphone", ["Décroche quand vous êtes occupé", "Renseigne et prend les rendez-vous", "Prend les messages, urgents compris",
                        "Récapitulatif à 12 h et à 19 h"]),
      ("Chaque matin", ["Les vendeurs à recontacter", "Les estimations sans mandat", "Les mandats qui arrivent à échéance",
                        "Les baisses de prix repérées"]),
      ("Toujours", ["Une seule fiche par client, tous canaux", "Bob se présente comme assistant IA", "Aucun appel sortant automatique",
                    "Vous gardez la main sur tout"])], ""),
    ("naomy", "Avec Naomy", "meg", "Se faire connaître",
     ["Vos biens publiés sur Facebook et Instagram", "Les mentions obligatoires toujours présentes", "Rien ne part sans votre accord"],
     "", False,
     "Avec Naomy : ce qui est inclus", "Naomy, l'assistante community manager de votre agence.",
     [("Les publications", ["Préparées à partir de vos biens", "Prix, honoraires et DPE repris de votre annonce",
                            "Sur votre Page Facebook et votre compte Instagram"]),
      ("Votre accord", ["Chaque post attend votre validation", "Vous changez le texte ou la date", "Vous annulez tant qu'il n'est pas parti"]),
      ("Toujours à jour", ["Un bien vendu ou loué n'est pas publié", "Une annonce incomplète n'est pas publiée",
                           "Un prix changé est relu avant l'envoi"]),
      ("Les résultats", ["Réactions et commentaires par post", "Les clics vers vos biens, comptés par Bob", "Dans votre espace agence"])], ""),
]
PRO_MOMENT = [("19 h 40", "Bob décroche, présente le T3 de la Croix-Rousse et propose un créneau."),
              ("19 h 44", "La visite de jeudi 10 h est dans votre agenda. Le client reçoit les photos sur WhatsApp."),
              ("Mercredi 8 h", "Vous trouvez le résumé de l'appel et le projet du client dans votre espace.")]
PRO_FAQ = [
    ("Combien ça coûte ?", "La fiche vérifiée, les demandes et le kit QR sont gratuits. Bob et Naomy sont des abonnements. Immo100 ne touche aucune commission sur vos ventes ou vos locations."),
    ("Pourquoi mon agence est-elle déjà là ?", "Immo100 recense toutes les agences de Lyon et de Rennes à partir du registre public Sirene de l'Insee."),
    ("Est-ce qu'une agence peut payer pour passer devant moi ?", "Non. Aucune agence ne paie pour être mieux classée. Nos critères sont publiés."),
    ("Bob remplace-t-il mes conseillers ?", "Non. Bob répond quand vous ne pouvez pas, se présente comme un assistant IA et vous passe la main."),
    ("Je peux corriger ou retirer ma fiche ?", "Oui, à tout moment, depuis votre fiche."),
]

STEPS_SCRIPT = """<script>(function(){var bs=document.querySelectorAll('.pro-step .more');bs.forEach(function(b){b.addEventListener('click',function(){
var open=b.getAttribute('aria-expanded')!=='true';bs.forEach(function(o){o.setAttribute('aria-expanded','false');var p=document.getElementById(o.getAttribute('aria-controls'));if(p)p.hidden=true;});
if(open){b.setAttribute('aria-expanded','true');var p=document.getElementById(b.getAttribute('aria-controls'));if(p){p.hidden=false;}}});});})();</script>"""


def agencies_page(agency: DirectoryAgency | None = None) -> str:
    """Lot 150 (23/12, validé par Thérèse) — « Vous êtes une agence » : ce que l'agence gagne à revendiquer sa fiche.
    Ouverte aussi depuis les e-mails et les lettres (?fiche=<adresse de la fiche>) : la page s'adresse alors à l'agence."""
    def icon(k, star):
        return (f'<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="{"#FFFFFF" if star else "#0A4F45"}" '
                f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_PRO_ICONS[k]}</svg>')

    cards, details = [], []
    for n, (key, who, ico, title, lines, offer, star, dtitle, dsub, cols, note) in enumerate(PRO_STEPS, 1):
        cards.append(f'<article class="pro-step{" star" if star else ""}"><div class="phead"><i>{icon(ico, star)}</i>'
                     f'<span class="who">{e(who)}</span></div><div class="n">Étape {n}</div><h3 class="d">{e(title)}</h3><ul>'
                     + "".join(f"<li>{e(x)}</li>" for x in lines)
                     + f'</ul><div class="foot"><button type="button" class="more" aria-expanded="false" aria-controls="inclus-{key}">'
                     f'Voir ce qui est inclus</button>{f"<span class=offer>{e(offer)}</span>" if offer else ""}</div></article>')
        details.append(f'<div class="pro-detail" id="inclus-{key}" hidden><h3 class="d">{e(dtitle)}</h3><p class="sub">{e(dsub)}</p>'
                       '<div class="cols">' + "".join(f'<div><b>{e(c)}</b><ul>' + "".join(f"<li>{e(x)}</li>" for x in items)
                                                     + "</ul></div>" for c, items in cols)
                       + "</div>" + (f'<p class="note">{e(note)}</p>' if note else "") + "</div>")
    moment = "".join(f"<div><b class=\"d\">{e(h)}</b><p>{e(t)}</p></div>" for h, t in PRO_MOMENT)
    faq = "".join(f'<div><b>{e(a)}</b><p>{e(b)}</p></div>' for a, b in PRO_FAQ)
    find = (f'<div class="pro-find" id="ma-fiche"><form id="find-agency" class="find" action="{e(immo100.url("recherche/"))}" method="get" role="search">'
            f'<label for="find-q" class="skip">Nom de votre agence</label><input id="find-q" name="q" maxlength="80" autocomplete="off" '
            f'placeholder="Nom de votre agence ou quartier" aria-controls="find-list" aria-expanded="false">'
            f'<button type="submit">C\'est mon agence</button></form><ul class="suggest" id="find-list" hidden></ul></div>')
    claim_href = "#ma-fiche"  # page générique : remonte à la recherche « Trouver ma fiche » (curseur dans le champ)
    if agency is not None and immo100.verified(agency):
        yours = (f'<div class="pro-yours"><b class="d">{e(agency.name)} : votre fiche est déjà vérifiée.</b>'
                 f'<p>Retrouvez vos demandes, votre kit QR et vos outils dans votre espace agence.</p>'
                 f'<a class="btn" href="{e(immo100.agency_url(agency))}">Voir ma fiche</a></div>')
    elif agency is not None:
        claim_href = immo100.claim_url(agency)
        where = ", ".join(filter(None, [agency.address, " ".join(filter(None, [agency.postal_code, agency.commune]))]))
        yours = (f'<div class="pro-yours"><b class="d">{e(agency.name)}, votre fiche vous attend.</b>'
                 f'<p>{e(where)} · SIREN {e(agency.siren or "")}</p><a class="btn" href="{e(claim_href)}">C\'est mon agence</a></div>')
    else:
        yours = find + '<p class="pro-small">Gratuit · sans engagement · aucune commission sur vos ventes ou vos locations</p>'
    example = (f'<figure class="pro-laptop"><div class="screen"><i></i><img src="{e(immo100.asset_url("espace-agence.jpg"))}" '
               f'width="1600" height="1000" alt="L\'espace agence Immo100 : premiers pas, vues de la fiche, demandes reçues, scans des QR, '
               f'dernières demandes et Bob, l\'assistant commercial" loading="eager"></div><div class="base"></div>'
               f'<figcaption>Votre espace agence (exemple, données fictives)</figcaption></figure>')
    body = f"""{PRO_CSS}<div class="dark hero"><div class="wrap">{header(dark=True)}<main id="contenu" class="pro-hero">
<div><span class="pro-kicker">Pour les agences de Lyon et de Rennes</span>
<h1 class="d">Votre agence est déjà sur Immo100. Prenez-en les commandes.</h1>
<p class="lead">Commencez gratuitement avec votre fiche. Ajoutez Bob, puis Naomy, quand vous le voulez.</p>
{yours}</div>{example}</main></div></div>
<div class="wrap">
<section class="pro-sec" aria-labelledby="etapes"><h2 class="d" id="etapes">Trois étapes, à votre rythme</h2>
<p class="sub">Chaque étape marche seule. La première est gratuite et le reste.</p>
<div class="pro-stepsgrid">{"".join(cards)}</div>{"".join(details)}</section>
<section class="pro-moment" aria-labelledby="moment"><div><div class="k">Un mardi, 19 h 40</div>
<h2 class="d" id="moment">Vous êtes en visite. Un acheteur appelle.</h2><p class="ex">Exemple avec Bob, données fictives.</p></div>
<div class="t">{moment}</div></section>
<section class="pro-sec pro-two" id="trouver"><div class="pro-steps"><h2 class="d" style="font-size:clamp(28px,3vw,34px);margin:0 0 16px">Trois minutes pour commencer</h2>
<div><b class="n d">1</b><span><b>Retrouvez votre fiche</b><p>Par le nom de l'agence ou le quartier.</p></span></div>
<div><b class="n d">2</b><span><b>Cliquez sur « C'est mon agence »</b><p>Un code à l'adresse de l'agence, ou votre carte professionnelle.</p></span></div>
<div><b class="n d">3</b><span><b>Votre espace s'ouvre</b><p>Logo, horaires, annonces : votre fiche affiche « Agence vérifiée ».</p></span></div>
{('<a class="btn" href="' + e(claim_href) + '">C&#39;est mon agence</a>') if agency is not None and not immo100.verified(agency) else ('<a class="btn" href="#ma-fiche">C&#39;est mon agence</a>' if agency is None else "")}</div>
<div class="pro-faq"><h2 class="d" style="font-size:clamp(28px,3vw,34px);margin:0 0 6px">Vos questions</h2>{faq}
<p class="note" style="margin-top:10px"><a href="{e(immo100.url('classement/'))}">Comment nous classons les agences</a></p></div></section>
<section class="pro-end"><div style="flex:1 1 320px"><h2 class="d">Vos concurrents du quartier sont aussi sur Immo100.</h2>
<p>Celle qui revendique sa fiche passe devant. C'est gratuit, et ça prend 3 minutes.</p></div>
<a class="btn" href="{e(claim_href)}">C'est mon agence</a></section></div>""" + STEPS_SCRIPT + (AGENCY_SCRIPT % {"api": json.dumps(immo100.api_url())} if agency is None else "")
    return layout(title="Vous êtes une agence immobilière ? · Immo100",
                  description="Votre agence est déjà dans l'annuaire Immo100 : revendiquez votre fiche gratuitement, passez en tête "
                              "de votre quartier et recevez toutes les demandes de vos clients.",
                  canonical=immo100.url("agences/"), body=body + (FOCUS_FIND if agency is None else ""),
                  robots="noindex,follow" if agency is not None else "index,follow")


FOCUS_FIND = """<script>document.querySelectorAll('a[href="#ma-fiche"]').forEach(function(a){a.addEventListener('click',function(ev){
var q=document.getElementById('find-q');if(!q)return;ev.preventDefault();q.scrollIntoView({behavior:'smooth',block:'center'});setTimeout(function(){q.focus();},350);});});</script>"""


def report_page(prefill: str = "") -> str:
    """Lot 169 — DSA, article 16 : signaler un contenu illicite sur n'importe quelle page d'Immo100."""
    crumb_html, _ = crumbs([("Immo100", immo100.url()), ("Signaler un contenu", None)])
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Signaler un contenu illicite</h1><div class="prose" style="margin-top:18px;max-width:640px">
<p>Une annonce, une photo ou un texte publié sur Immo100 vous semble contraire à la loi ? Décrivez-le ici. Une personne de l'équipe l'examine, sans outil automatique, et vous informe de sa décision par e-mail.</p>
<p class="note">Pour une simple erreur sur une fiche (adresse, nom, agence fermée), utilisez plutôt le lien « Signaler une erreur ou demander le retrait » de la fiche. Les règles sont décrites dans les <a href="{e(immo100.url('cgu/'))}">conditions d'utilisation</a>, section « Signalement et modération des contenus ».</p></div>
<form id="report" novalidate style="max-width:640px;margin-top:18px">
<input type="hidden" name="kind" value="ILLEGAL">
<label class="field">Page concernée<input name="page" type="url" maxlength="300" required value="{e(prefill)}" placeholder="{e(immo100.url('agence/…/'))}"></label>
<label class="field">Pourquoi ce contenu est-il illicite ?<textarea name="message" maxlength="2000" required></textarea></label>
<label class="field">Votre nom<input name="name" maxlength="120" required autocomplete="name"></label>
<label class="field">Votre e-mail<input name="email" type="email" maxlength="255" required autocomplete="email"></label>
<label class="check"><input type="checkbox" name="good_faith" required><span>{e(GOOD_FAITH)}</span></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn pine" type="submit">Envoyer le signalement</button><div class="msg" role="status" hidden></div></form>
<p class="note" style="margin-top:18px;max-width:640px">Vos nom et e-mail servent seulement à traiter ce signalement ; ils sont effacés 12 mois après la décision (voir la <a href="{e(immo100.url('confidentialite/'))}">politique de confidentialité</a>).</p>
</main></div>"""
    script = SCRIPT % {"api": json.dumps(immo100.api_url()), "slug": json.dumps("")}
    return layout(title="Signaler un contenu · Immo100", description="Signaler un contenu illicite publié sur Immo100.",
                  canonical=immo100.url("signaler/"), body=body + script, robots="noindex,follow")


def ranking_page() -> str:
    crumb_html, _ = crumbs([("Immo100", immo100.url()), ("Comment nous classons les agences", None)])
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Comment nous classons les agences</h1><div class="prose" style="margin-top:24px">
<p>Immo100 est un annuaire : il ne vend pas de biens, ne touche aucune commission sur les ventes ou les locations, et <strong>aucune agence ne paie pour être classée devant une autre</strong>.</p>
<p>Dans les listes d'agences d'une ville ou d'un quartier, l'ordre suit ces règles :</p>
<ol><li><strong>Les agences vérifiées d'abord</strong> : elles ont revendiqué et complété leur fiche, gratuitement. <strong>Puis celles qui reçoivent les demandes sur Immo100</strong> : vous pouvez leur écrire depuis leur fiche.</li>
<li><strong>Puis un ordre qui change chaque jour</strong>, pour qu'aucune agence ne soit toujours en tête.</li></ol>
<p>Avoir Bob, l'assistant IA qu'une agence peut ajouter à sa fiche, ne change pas son classement.</p>
<p>Les fiches non revendiquées sont créées à partir des données publiques de l'Insee (base Sirene). Une agence peut demander la correction ou le retrait de sa fiche depuis celle-ci.</p>
<p>Si une mise en avant payante était un jour proposée, elle porterait la mention « Sponsorisé ».</p>
<p class="note">Ces informations sont données en application de l'article L111-7 du Code de la consommation.</p></div></main></div>"""
    return layout(title="Comment nous classons les agences · Immo100",
                  description="Les critères de classement des agences dans l'annuaire Immo100 : aucun critère payant.",
                  canonical=immo100.url("classement/"), body=body)


def message_page(title: str, text: str, status_label: str = "") -> str:
    body = (f'<div class="wrap">{header()}<main id="contenu" class="page"><h1 class="d">{e(title)}</h1>'
            f'<p class="lead" style="color:var(--text)">{e(text)}</p><p style="margin-top:28px">'
            f'<a class="btn line" href="{e(immo100.url())}">Retour à l\'annuaire</a></p></main></div>')
    return layout(title=f"{title} · Immo100", description=text, canonical=immo100.url(), body=body, robots="noindex,follow")


def sitemap(agencies: list[DirectoryAgency], zone_slugs: list[str], articles: list | None = None,
            extra: list[str] | None = None) -> str:
    urls = [immo100.url(), immo100.url("agences/"), immo100.url("classement/"), immo100.url("journal/"),
            immo100.url("prix-m2/"), *[immo100.url(f"prix-m2/{c}/") for c in CITIES],
            *[immo100.url(f"prix-m2/{z}/") for z in all_zones()],  # lot 181
            immo100.url("mentions-legales/"), immo100.url("cgu/"), immo100.url("confidentialite/")] + \
        [immo100.place_url(c) for c in CITIES] + [immo100.place_url(z) for z in zone_slugs] + \
        [immo100.url(f"journal/{a.slug}/") for a in articles or []] + [immo100.agency_url(a) for a in agencies] + \
        list(extra or [])  # lot 182 : prix au m² des régions, départements et communes
    body = "".join(f"<url><loc>{e(u)}</loc></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'


def robots_txt() -> str:
    return f"User-agent: *\nAllow: /\nDisallow: /recherche/\nDisallow: /api/\n\nSitemap: {immo100.url('sitemap.xml')}\n"
