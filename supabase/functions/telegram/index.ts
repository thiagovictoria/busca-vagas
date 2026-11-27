// Funcao "telegram" (Supabase Edge Function) - sempre no ar.
//  - Recebe o toque no botao "✅ Inscrito" das mensagens do Garimpo (webhook do Telegram):
//    marca a vaga como "Em analise" (igual ao site) e apaga a mensagem.
//  - Recebe o aviso do banco quando a vaga e marcada como inscrita pelo site: apaga a mensagem.
//  O Telegram so deixa apagar mensagens com ate 48h; nas mais antigas, a mensagem e editada
//  para "✅ Inscrito" e perde os botoes.
// Segredos (definidos pelo workflow "Publicar funcao do Telegram"):
//  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_WEBHOOK_SECRET, GARIMPO_SECRET_KEY

const TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
const CHAT = Deno.env.get("TELEGRAM_CHAT_ID") ?? "";
const SEGREDO = Deno.env.get("TELEGRAM_WEBHOOK_SECRET") ?? "";
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";
const LINKEDIN_ATIVO = false;
const ANTES_DA_INSCRICAO = ["nova", "aprovada", "descartada"];

async function tg(metodo: string, corpo: Record<string, unknown>) {
  const r = await fetch(`https://api.telegram.org/bot${TOKEN}/${metodo}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(corpo),
  });
  return await r.json();
}

function sb(caminho: string, init: RequestInit = {}) {
  const h: Record<string, string> = {
    apikey: SB_KEY,
    "content-type": "application/json",
    "x-origem": "telegram",
    ...(init.headers as Record<string, string> ?? {}),
  };
  if (SB_KEY.startsWith("eyJ")) h.Authorization = `Bearer ${SB_KEY}`;
  return fetch(`${SB_URL}/rest/v1/${caminho}`, { ...init, headers: h });
}

async function um(caminho: string) {
  const r = await sb(caminho);
  const linhas = r.ok ? await r.json() : [];
  return linhas[0] ?? null;
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Apaga (ou, se tiver mais de 48h, edita) a mensagem da vaga e esquece o registro.
async function limpar(chave: string) {
  const aviso = await um(`telegram_avisos?chave_unica=eq.${encodeURIComponent(chave)}&select=chat_id,message_id`);
  if (!aviso) return;
  const apagou = await tg("deleteMessage", { chat_id: aviso.chat_id, message_id: aviso.message_id });
  if (!apagou.ok) {
    const v = await um(`vagas?chave_unica=eq.${encodeURIComponent(chave)}&select=titulo,empresa`);
    const quando = new Date().toLocaleString("pt-BR", {
      timeZone: "America/Sao_Paulo", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
    });
    await tg("editMessageText", {
      chat_id: aviso.chat_id,
      message_id: aviso.message_id,
      parse_mode: "HTML",
      text: `✅ <b>Inscrito</b> em ${quando}\n${esc(v?.titulo ?? "")}\n${esc(v?.empresa ?? "")}`,
      reply_markup: { inline_keyboard: [] },
    });
  }
  await sb(`telegram_avisos?chave_unica=eq.${encodeURIComponent(chave)}`, { method: "DELETE" });
}

// ---------- Alertas de saude (robo_alertas: 1 vez a cada `horas` por tipo) ----------
async function alertar(tipo: string, texto: string, horas = 6) {
  const ult = await um(`robo_alertas?tipo=eq.${tipo}&select=enviado_em`).catch(() => null);
  if (ult && Date.now() - new Date(ult.enviado_em).getTime() < horas * 3600e3) return;
  await tg("sendMessage", { chat_id: CHAT, text: texto });
  await sb("robo_alertas?on_conflict=tipo", {
    method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
    body: JSON.stringify({ tipo, enviado_em: new Date().toISOString(), texto }),
  });
}

async function resolver(tipo: string, texto: string) {
  const ult = await um(`robo_alertas?tipo=eq.${tipo}&select=tipo`).catch(() => null);
  if (!ult) return;
  await sb(`robo_alertas?tipo=eq.${tipo}`, { method: "DELETE" });
  await tg("sendMessage", { chat_id: CHAT, text: `✅ Resolvido: ${texto}`, disable_notification: true });
}

// Vigia (chamado pelo pg_cron a cada 15 min): a coleta rodou? o LinkedIn atualizou?
async function vigia() {
  const brt = new Date(Date.now() - 3 * 3600e3);              // Brasilia = UTC-3
  const dia = brt.getUTCDay(), min = brt.getUTCHours() * 60 + brt.getUTCMinutes();
  if (dia === 0 || dia === 6 || min < 9 * 60 + 45 || min > 22 * 60 + 15) return "fora do horario";
  const ult = await um("execucoes?select=executado_em,sucesso&order=executado_em.desc&limit=1");
  const idade = ult ? (Date.now() - new Date(ult.executado_em).getTime()) / 60e3 : Infinity;
  if (idade > 75) {
    await alertar("sem_execucao", "⚠️ Nenhuma coleta Gupy rodou na ultima 1h15.\n" +
      "Causas provaveis: despertador do Supabase (pg_cron), chave do GitHub expirada no Vault " +
      "ou GitHub Actions fora do ar.");
  } else {
    await resolver("sem_execucao", "as coletas voltaram a rodar.");
  }
  // LinkedIn pausado no GitHub (vai para o Acer): conferencia do LinkedIn desligada por enquanto.
  if (LINKEDIN_ATIVO && min >= 11 * 60) {
    const li = await um("robo_estado?chave=eq.linkedin_ultima_coleta_ok&select=valor");
    const horas = li ? (Date.now() - new Date(li.valor).getTime()) / 3600e3 : Infinity;
    if (horas > 3) {
      await alertar("li_parado", `⚠️ LinkedIn: nenhuma coleta valida ha ${isFinite(horas) ? Math.floor(horas) + " h" : "muito tempo"}.`);
    } else {
      await resolver("li_parado", "LinkedIn: as coletas voltaram.");
    }
  }
  return "ok";
}

// Toque no botao "✅ Inscrito".
async function botaoInscrito(cq: any) {
  const dono = String(cq.from?.id) === CHAT && String(cq.message?.chat?.id) === CHAT;
  const chave = String(cq.data ?? "").startsWith("insc:") ? String(cq.data).slice(5) : "";
  if (!dono || !chave) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Ação não permitida." });
    return;
  }
  if (chave === "teste") {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "✅ Botão funcionando (mensagem de teste)." });
    await tg("deleteMessage", { chat_id: cq.message.chat.id, message_id: cq.message.message_id });
    return;
  }
  const c = await um(`candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status,data_inscricao,inscrito_por`);
  if (!c) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Vaga não encontrada no painel." });
    return;
  }
  if (ANTES_DA_INSCRICAO.includes(c.status)) {
    const patch: Record<string, unknown> = { status: "em_analise" };
    if (!c.data_inscricao) patch.data_inscricao = new Date().toISOString();
    if (!c.inscrito_por) patch.inscrito_por = "voce";
    const r = await sb(`candidaturas?chave_unica=eq.${encodeURIComponent(chave)}`, {
      method: "PATCH",
      headers: { Prefer: "return=minimal" },
      body: JSON.stringify(patch),
    });
    if (!r.ok) {
      await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Não consegui marcar. Tente pelo painel." });
      return;
    }
  }
  await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "✅ Marcada como inscrita (Em análise)." });
  await limpar(chave);
}

Deno.serve(async (req) => {
  try {
    return await atender(req);
  } catch (e) {
    await alertar("funcao_telegram", `⚠️ Supabase: a funcao "telegram" deu erro.\n${String(e).slice(0, 300)}`)
      .catch(() => {});
    return new Response("erro", { status: 500 });
  }
});

async function atender(req: Request): Promise<Response> {
  if (req.method !== "POST") return new Response("ok");
  let corpo: any = {};
  try {
    corpo = await req.json();
  } catch {
    return new Response("json invalido", { status: 400 });
  }

  // 1) Webhook do Telegram (so com o segredo combinado no setWebhook)
  if (req.headers.get("x-telegram-bot-api-secret-token")) {
    if (req.headers.get("x-telegram-bot-api-secret-token") !== SEGREDO) {
      return new Response("nao autorizado", { status: 401 });
    }
    if (corpo.callback_query) await botaoInscrito(corpo.callback_query);
    return new Response("ok");
  }

  // 2) Aviso do banco: vaga marcada como inscrita pelo site.
  //    So age se o banco confirmar que a vaga ja passou da inscricao (chamada sem efeito caso contrario).
  if (corpo.tipo === "limpar" && typeof corpo.chave_unica === "string") {
    const c = await um(`candidaturas?chave_unica=eq.${encodeURIComponent(corpo.chave_unica)}&select=status`);
    if (c && !ANTES_DA_INSCRICAO.includes(c.status)) await limpar(corpo.chave_unica);
    return new Response("ok");
  }

  // 3) Vigia do pg_cron
  if (corpo.tipo === "vigia") return new Response(await vigia());

  return new Response("nada a fazer", { status: 400 });
}
