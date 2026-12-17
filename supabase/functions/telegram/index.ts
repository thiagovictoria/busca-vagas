// Funcao "telegram" (Supabase Edge Function) - sempre no ar.
//  - Recebe o toque nos botoes das mensagens do Garimpo (webhook do Telegram):
//    "✅ Inscrito"  -> marca a vaga como "Em analise" (igual ao site) e apaga a mensagem;
//    "🗑 Descartar" -> manda a vaga para "Descartadas" (igual ao site) e apaga a mensagem.
//  - Recebe o aviso do banco quando a vaga e inscrita ou descartada pelo site: apaga a mensagem.
//  O Telegram so deixa apagar mensagens com ate 48h; nas mais antigas, a mensagem e editada
//  ("✅ Inscrito" ou "🗑 Descartada") e perde os botoes.
// Segredos (definidos pelo workflow "Publicar funcao do Telegram"):
//  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_WEBHOOK_SECRET, GARIMPO_SECRET_KEY

const TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
const CHAT = Deno.env.get("TELEGRAM_CHAT_ID") ?? "";   // seu usuario: so os seus toques valem
// Grupo "Garimpo" no Telegram, com topicos (numeros nao sao segredo)
const GRUPO = Deno.env.get("TELEGRAM_GRUPO_ID") || "-1005893270047";
const TOPICO = { vagas: 2, emails: 4, robos: 6 };
const SEGREDO = Deno.env.get("TELEGRAM_WEBHOOK_SECRET") ?? "";
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";
const LINKEDIN_ATIVO = false;
const PARA_AVALIAR = ["nova", "aprovada"];          // a mensagem so existe enquanto a vaga esta aqui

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
async function limpar(chave: string, final = "") {   // final: "descartada" | "eliminada" | "repetida" | "" (inscrita)
  const aviso = await um(`telegram_mensagens?chave_unica=eq.${encodeURIComponent(chave)}&select=chat_id,message_id`);
  if (!aviso) return;
  const apagou = await tg("deleteMessage", { chat_id: aviso.chat_id, message_id: aviso.message_id });
  if (!apagou.ok) {
    const v = await um(`garimpo_vagas?chave_unica=eq.${encodeURIComponent(chave)}&select=titulo,empresa`);
    const quando = new Date().toLocaleString("pt-BR", {
      timeZone: "America/Sao_Paulo", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
    });
    await tg("editMessageText", {
      chat_id: aviso.chat_id,
      message_id: aviso.message_id,
      parse_mode: "HTML",
      text: `${final === "repetida" ? "🔁 <b>Juntada com outra vaga</b>" : final === "eliminada" ? "⛔ <b>Eliminada</b>" : final === "descartada" ? "🗑 <b>Descartada</b>" : "✅ <b>Inscrito</b>"} em ${quando}\n${esc(v?.titulo ?? "")}\n${esc(v?.empresa ?? "")}`,
      reply_markup: { inline_keyboard: [] },
    });
  }
  await sb(`telegram_mensagens?chave_unica=eq.${encodeURIComponent(chave)}`, { method: "DELETE" });
}

// ---------- Alertas de saude (robo_alertas: 1 vez a cada `horas` por tipo) ----------
async function alertar(tipo: string, texto: string, horas = 6) {
  const ult = await um(`sistema_alertas?tipo=eq.${tipo}&select=enviado_em`).catch(() => null);
  if (ult && Date.now() - new Date(ult.enviado_em).getTime() < horas * 3600e3) return;
  await tg("sendMessage", { chat_id: GRUPO, message_thread_id: TOPICO.robos, text: texto });
  await sb("sistema_alertas?on_conflict=tipo", {
    method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
    body: JSON.stringify({ tipo, enviado_em: new Date().toISOString(), texto }),
  });
}

async function resolver(tipo: string, texto: string) {
  const ult = await um(`sistema_alertas?tipo=eq.${tipo}&select=tipo`).catch(() => null);
  if (!ult) return;
  await sb(`sistema_alertas?tipo=eq.${tipo}`, { method: "DELETE" });
  await tg("sendMessage", { chat_id: GRUPO, message_thread_id: TOPICO.robos, text: `✅ Resolvido: ${texto}`, disable_notification: true });
}

// Vigia (chamado pelo pg_cron a cada 15 min): a coleta rodou? o LinkedIn atualizou?
async function conferirTarefas() {
  const brt = new Date(Date.now() - 3 * 3600e3);              // Brasilia = UTC-3
  const hoje = brt.toISOString().slice(0, 10);
  const feito: string[] = [];
  if (brt.getUTCDay() === 1) {
    const r = await um("sistema_estado?chave=eq.resumo_semanal_ultimo_ok&select=valor");
    const ok = r && new Date(new Date(r.valor).getTime() - 3 * 3600e3).toISOString().slice(0, 10) === hoje;
    if (!ok) await alertar("resumo_nao_rodou", "⚠️ O resumo semanal de hoje não foi enviado (o robô não rodou ou falhou antes de avisar).\n" +
      "Rodar à mão: GitHub > Actions > \"E-mail · Resumo semanal\" > Run workflow.", 20);
    feito.push(`resumo:${ok ? "ok" : "alerta"}`);
  }
  if (brt.getUTCDate() === 1) {
    const e = await um("empresas_execucoes?select=executado_em,terminado_em,sucesso&order=executado_em.desc&limit=1");
    const ok = e && e.terminado_em && new Date(new Date(e.executado_em).getTime() - 3 * 3600e3).toISOString().slice(0, 10) === hoje;
    if (!ok) await alertar("empresas_nao_rodou", "⚠️ A atualização mensal das listas de empresas não terminou hoje (não rodou ou parou no meio).\n" +
      "Rodar à mão: GitHub > Actions > \"Empresas · Atualizar listas\" > Run workflow.", 20);
    feito.push(`empresas:${ok ? "ok" : "alerta"}`);
  }
  return feito.join(" ") || "nada hoje";
}

async function vigia() {
  const brt = new Date(Date.now() - 3 * 3600e3);              // Brasilia = UTC-3
  const dia = brt.getUTCDay(), min = brt.getUTCHours() * 60 + brt.getUTCMinutes();
  if (dia === 0 || dia === 6 || min < 9 * 60 + 45 || min > 22 * 60 + 15) return "fora do horario";
  for (const [tabela, tipo, nome] of [["gupy_execucoes", "sem_execucao", "Gupy"],
                                       ["solides_execucoes", "solides_sem_execucao", "Sólides"],
                                       ["greenhouse_execucoes", "greenhouse_sem_execucao", "Greenhouse"],
                                       ["ashby_execucoes", "ashby_sem_execucao", "Ashby"],
                                       ["lever_execucoes", "lever_sem_execucao", "Lever"],
                                       ["indeed_execucoes", "indeed_sem_execucao", "Indeed"],
                                       ["firjan_execucoes", "firjan_sem_execucao", "Firjan"]]) {
    const ult = await um(`${tabela}?select=executado_em,sucesso&order=executado_em.desc&limit=1`);
    const idade = ult ? (Date.now() - new Date(ult.executado_em).getTime()) / 60e3 : Infinity;
    if (idade > 75) {
      await alertar(tipo, `⚠️ Nenhuma coleta ${nome} rodou na ultima 1h15.\n` +
        "Causas provaveis: despertador do Supabase (pg_cron), chave do GitHub expirada no Vault " +
        "ou GitHub Actions fora do ar.");
    } else {
      await resolver(tipo, `as coletas ${nome} voltaram a rodar.`);
    }
  }
  // LinkedIn pausado no GitHub (vai para o Acer): conferencia do LinkedIn desligada por enquanto.
  if (LINKEDIN_ATIVO && min >= 11 * 60) {
    const li = await um("sistema_estado?chave=eq.linkedin_ultima_coleta_ok&select=valor");
    const horas = li ? (Date.now() - new Date(li.valor).getTime()) / 3600e3 : Infinity;
    if (horas > 3) {
      await alertar("li_parado", `⚠️ LinkedIn: nenhuma coleta valida ha ${isFinite(horas) ? Math.floor(horas) + " h" : "muito tempo"}.`);
    } else {
      await resolver("li_parado", "LinkedIn: as coletas voltaram.");
    }
  }
  return "ok";
}

// Toque nos botoes "✅ Inscrito" (insc:<chave>) e "🗑 Descartar" (desc:<chave>).
// Botoes das respostas de recrutadores (funcao "email-resposta"):
//   "eml:<id>"  -> aplica o status sugerido na candidatura;  "emli:<id>" -> ignora.
const NOME_STATUS: Record<string, string> = {
  em_analise: "Em análise", case: "Teste", entrevista: "Entrevista", proposta: "Proposta", reprovado: "Não avançou",
};
// Some do grupo (a resposta fica no aviso rapido da tela). Mensagens com +48 h o Telegram nao deixa apagar:
// ai so tira os botoes e marca como resolvido.
async function sumir(chat: number | string, mid: number, textoAntigo = "") {
  const r = await tg("deleteMessage", { chat_id: chat, message_id: mid });
  if (!r.ok) {
    await tg("editMessageText", { chat_id: chat, message_id: mid, parse_mode: "HTML", disable_web_page_preview: true,
      text: `${esc(textoAntigo)}\n\n<b>✔ Resolvido</b>`, reply_markup: { inline_keyboard: [] } });
  }
}

async function botaoEmail(cq: any, dados: string) {
  const visto = dados.startsWith("emv:");
  const aplicar = dados.startsWith("eml:");
  const id = dados.slice(visto ? 4 : aplicar ? 4 : 5);
  const e = await um(`garimpo_emails?id=eq.${encodeURIComponent(id)}&select=id,chave_unica,status_sugerido,situacao,assunto`);
  if (!e) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "E-mail não encontrado." });
    return;
  }
  let aviso = visto ? "Visto." : "Ignorado.";
  if (aplicar && e.situacao === "pendente" && e.chave_unica && e.status_sugerido) {
    const c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(e.chave_unica)}&select=data_inscricao,inscrito_por`);
    const patch: Record<string, unknown> = { status: e.status_sugerido };
    if (c && !c.data_inscricao) patch.data_inscricao = new Date().toISOString();
    if (c && !c.inscrito_por) patch.inscrito_por = "voce";
    const r = await sb(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(e.chave_unica)}`, {
      method: "PATCH", headers: { Prefer: "return=minimal" }, body: JSON.stringify(patch) });
    if (!r.ok) {
      await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Não consegui atualizar. Tente pelo painel." });
      return;
    }
    aviso = `✅ Movida para ${NOME_STATUS[e.status_sugerido] ?? e.status_sugerido}.`;
  } else if (aplicar && e.situacao !== "pendente") {
    aviso = "Esse e-mail já foi resolvido.";
  }
  if (e.situacao === "pendente" || (visto && e.situacao === "sem_acao")) {
    await sb(`garimpo_emails?id=eq.${encodeURIComponent(id)}`, { method: "PATCH", headers: { Prefer: "return=minimal" },
      body: JSON.stringify({ situacao: aplicar ? "aplicado" : visto ? "visto" : "ignorado", resolvido_em: new Date().toISOString() }) });
  }
  await tg("answerCallbackQuery", { callback_query_id: cq.id, text: aviso });
  // a mensagem some do grupo (o resultado aparece no aviso rapido; o registro fica no banco)
  await sumir(cq.message.chat.id, cq.message.message_id, `${cq.message.text ?? ""}\n\n${aviso}`);
}

// Vagas repetidas entre plataformas: "rep:<chave>" junta com a original sugerida; "nrep:<chave>" dispensa a sugestao.
const ETAPA: Record<string, number> = { nova: 0, descartada: 0, eliminada: 0, aprovada: 1, inscrita: 2, reprovado: 2,
  sem_retorno: 2, em_analise: 3, case: 4, entrevista: 4, proposta: 5, contratado: 6 };

async function patchCand(filtro: string, valores: Record<string, unknown>) {
  return await sb(`garimpo_candidaturas?${filtro}`, { method: "PATCH", headers: { Prefer: "return=minimal" },
    body: JSON.stringify(valores) });
}

async function semBotoesRepetida(cq: any) {
  const teclado = (cq.message?.reply_markup?.inline_keyboard ?? [])
    .map((l: any[]) => l.filter((b) => !/^n?rep:/.test(b.callback_data ?? "")))
    .filter((l: any[]) => l.length);
  await tg("editMessageReplyMarkup", { chat_id: cq.message.chat.id, message_id: cq.message.message_id,
    reply_markup: { inline_keyboard: teclado } });
}

async function botaoRepetida(cq: any, dados: string) {
  const juntar = dados.startsWith("rep:");
  const chave = dados.slice(juntar ? 4 : 5);
  const c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status,possivel_repetida_de`);
  if (!c) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Vaga não encontrada no painel." });
    return;
  }
  if (!juntar) {
    await patchCand(`chave_unica=eq.${encodeURIComponent(chave)}`, { possivel_repetida_de: "-" });
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Ok, não é repetida." });
    await semBotoesRepetida(cq);
    return;
  }
  let origChave = c.possivel_repetida_de;
  let o = origChave && origChave !== "-"
    ? await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(origChave)}&select=chave_unica,status,repetida_de`) : null;
  if (o?.repetida_de) {
    origChave = o.repetida_de;
    o = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(origChave)}&select=chave_unica,status,repetida_de`);
  }
  if (!o) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Não achei a vaga original. Junte pelo painel." });
    return;
  }
  // a original e a mais adiantada no processo
  let copia = chave;
  if ((ETAPA[c.status] ?? 0) > (ETAPA[o.status] ?? 0)) [copia, origChave] = [origChave, chave];
  await patchCand(`chave_unica=eq.${encodeURIComponent(copia)}`, { repetida_de: origChave, repetida_origem: "manual", possivel_repetida_de: null });
  await patchCand(`repetida_de=eq.${encodeURIComponent(copia)}`, { repetida_de: origChave });
  await patchCand(`chave_unica=eq.${encodeURIComponent(origChave)}`, { possivel_repetida_de: null });
  await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "🔁 Juntada com a outra (conta uma vez só)." });
  if (copia === chave) await tg("deleteMessage", { chat_id: cq.message.chat.id, message_id: cq.message.message_id });
  else await semBotoesRepetida(cq);
}

// ---------- Desistencia (/desisti e botao "Desisti" nos avisos de e-mail) ----------
// Candidatura "Em analise" -> "Nao avancou" marcada como desistencia sua (nao conta como resposta da empresa).
const MOTIVOS_SAIDA = ["Teste fora do perfil", "Salário abaixo do esperado", "Local ou modelo de trabalho",
  "Vaga diferente do anunciado", "Empresa ou processo ruim", "Aceitei outra proposta", "Perdi o interesse"];
const EM_ANALISE = ["aprovada", "inscrita", "em_analise"];
const curto = (t: string, n = 48) => (t.length > n ? t.slice(0, n - 1) + "…" : t);

async function tituloDaVaga(chave: string) {
  const v = await um(`garimpo_vagas?chave_unica=eq.${encodeURIComponent(chave)}&select=titulo,empresa`);
  return v ? `${v.titulo}${v.empresa ? " — " + v.empresa : ""}` : chave;
}

// "/desisti": lista as candidaturas em analise como botoes
async function comandoDesisti(msg: any) {
  const fio = msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {};
  const r = await sb(`garimpo_candidaturas?status=in.(${EM_ANALISE.join(",")})&repetida_de=is.null&select=chave_unica&order=data_inscricao.desc.nullslast&limit=40`);
  const cands: any[] = r.ok ? await r.json() : [];
  if (!cands.length) {
    await tg("sendMessage", { chat_id: msg.chat.id, ...fio, text: "Nenhuma candidatura em análise no momento." });
    return;
  }
  const lista = cands.map((c) => `"${String(c.chave_unica).replace(/"/g, "")}"`).join(",");
  const rv = await sb(`garimpo_vagas?chave_unica=in.(${encodeURIComponent(lista)})&select=chave_unica,titulo,empresa`);
  const vagas: any[] = rv.ok ? await rv.json() : [];
  const por = new Map(vagas.map((v) => [v.chave_unica, v]));
  const teclado = cands.filter((c) => `ds:${c.chave_unica}`.length <= 64).map((c) => {
    const v = por.get(c.chave_unica);
    return [{ text: curto(v ? `${v.titulo}${v.empresa ? " · " + v.empresa : ""}` : c.chave_unica, 56), callback_data: `ds:${c.chave_unica}` }];
  });
  teclado.push([{ text: "Cancelar", callback_data: "dc:" }]);
  await tg("sendMessage", { chat_id: msg.chat.id, ...fio, text: "🚪 Qual candidatura você desistiu?", reply_markup: { inline_keyboard: teclado } });
}

// "ds:<chave>" (escolheu a vaga) | "dm<i>:<chave>" (escolheu o motivo) | "dc:" (cancelar)
async function botaoDesistir(cq: any, dados: string) {
  const chat = cq.message.chat.id, mid = cq.message.message_id;
  const doLista = String(cq.message.text ?? "").startsWith("🚪 Qual");
  if (dados.startsWith("dc:")) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id });
    await tg("deleteMessage", { chat_id: chat, message_id: mid });
    return;
  }
  if (dados.startsWith("ds:")) {
    const chave = dados.slice(3);
    const c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status`);
    if (!c || !EM_ANALISE.includes(c.status)) {
      await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Essa vaga não está mais em análise." });
      return;
    }
    const teclado = MOTIVOS_SAIDA.map((m, i) => [{ text: m, callback_data: `dm${i}:${chave}` }]);
    teclado.push([{ text: "Cancelar", callback_data: "dc:" }]);
    const titulo = await tituloDaVaga(chave);
    const texto = `🚪 <b>Por que você desistiu?</b>\n${esc(titulo)}`;
    await tg("answerCallbackQuery", { callback_query_id: cq.id });
    if (doLista) {
      await tg("editMessageText", { chat_id: chat, message_id: mid, parse_mode: "HTML", text: texto, reply_markup: { inline_keyboard: teclado } });
    } else {   // veio de um aviso de e-mail: a pergunta vai em mensagem nova, o aviso fica como esta
      await tg("sendMessage", { chat_id: chat, ...(cq.message.message_thread_id ? { message_thread_id: cq.message.message_thread_id } : {}),
        reply_parameters: { message_id: mid, allow_sending_without_reply: true },
        parse_mode: "HTML", text: texto, reply_markup: { inline_keyboard: teclado } });
    }
    return;
  }
  const m = /^dm(\d):(.+)$/.exec(dados);
  const motivo = m ? MOTIVOS_SAIDA[Number(m[1])] : undefined;
  if (!m || !motivo) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Ação não reconhecida." });
    return;
  }
  const chave = m[2];
  const c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status`);
  if (!c || !EM_ANALISE.includes(c.status)) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Essa vaga não está mais em análise." });
    await tg("deleteMessage", { chat_id: chat, message_id: mid });
    return;
  }
  const r = await patchCand(`chave_unica=eq.${encodeURIComponent(chave)}`, { status: "reprovado", encerrada_por: "eu", motivo_saida: motivo });
  if (!r.ok) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Não consegui salvar. Tente pelo painel." });
    return;
  }
  await tg("answerCallbackQuery", { callback_query_id: cq.id, text: `🚪 Desistência registrada (${motivo}). Vai para Não avançou.`, show_alert: false });
  // some a pergunta e, se veio de um aviso de e-mail, o aviso tambem (ja foi tratado)
  const aviso = cq.message.reply_to_message;
  await sumir(chat, mid, `Desistência registrada: ${motivo}`);
  if (aviso?.message_id && aviso.from?.is_bot) {
    await sb(`garimpo_emails?telegram_message_id=eq.${aviso.message_id}&situacao=eq.pendente`, { method: "PATCH", headers: { Prefer: "return=minimal" },
      body: JSON.stringify({ situacao: "aplicado", resolvido_em: new Date().toISOString() }) });
    await sumir(chat, aviso.message_id, String(aviso.text ?? ""));
  }
}

async function botao(cq: any) {
  const dono = String(cq.from?.id) === CHAT && [CHAT, GRUPO].includes(String(cq.message?.chat?.id));
  const dados = String(cq.data ?? "");
  if (dono && (dados.startsWith("eml:") || dados.startsWith("emli:") || dados.startsWith("emv:"))) return await botaoEmail(cq, dados);
  if (dono && (dados.startsWith("ds:") || dados.startsWith("dc:") || /^dm\d:/.test(dados))) return await botaoDesistir(cq, dados);
  if (dono && (dados.startsWith("rep:") || dados.startsWith("nrep:"))) return await botaoRepetida(cq, dados);
  // "elim:" = confirmar a eliminacao feita pela maquina (vaga sai da revisao e nao entra em nenhuma conta)
  let acao = dados.startsWith("insc:") ? "insc" : dados.startsWith("desc:") ? "desc" : dados.startsWith("elim:") ? "elim" : "";
  let chave = acao ? dados.slice(5) : "";
  if (!dono || !chave) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Ação não permitida." });
    return;
  }
  if (chave === "teste") {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "✅ Botão funcionando (mensagem de teste)." });
    await tg("deleteMessage", { chat_id: cq.message.chat.id, message_id: cq.message.message_id });
    return;
  }
  let c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status,data_inscricao,inscrito_por,repetida_de`);
  // vaga repetida de outra plataforma: a acao vale para a original
  if (c?.repetida_de) {
    chave = c.repetida_de;
    c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}&select=status,data_inscricao,inscrito_por,repetida_de`);
  }
  if (!c) {
    await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Vaga não encontrada no painel." });
    return;
  }
  // mensagens antigas de vaga eliminada tinham "Descartar": vale como "Eliminar"
  if (acao === "desc") {
    const v = await um(`garimpo_vagas?chave_unica=eq.${encodeURIComponent(chave)}&select=match_recomendacao`);
    if (v?.match_recomendacao === "eliminado") acao = "elim";
  }
  const final = acao === "insc" ? "" : acao === "elim" ? "eliminada" : "descartada";
  if (PARA_AVALIAR.includes(c.status)) {
    const patch: Record<string, unknown> = { status: acao === "insc" ? "em_analise" : final };
    if (acao === "insc" && !c.data_inscricao) patch.data_inscricao = new Date().toISOString();
    if (acao === "insc" && !c.inscrito_por) patch.inscrito_por = "voce";
    const r = await sb(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(chave)}`, {
      method: "PATCH",
      headers: { Prefer: "return=minimal" },
      body: JSON.stringify(patch),
    });
    if (!r.ok) {
      await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Não consegui marcar. Tente pelo painel." });
      return;
    }
  }
  const texto = acao === "insc" ? "✅ Marcada como inscrita (Em análise)."
    : acao === "elim" ? "⛔ Eliminação confirmada (não entra em nenhuma conta)."
    : "🗑 Vaga descartada (veja em Descartadas no painel).";
  await tg("answerCallbackQuery", { callback_query_id: cq.id, text: texto });
  await limpar(chave, final);
  // tocou na mensagem da copia: ela tambem sai do grupo
  if (chave !== dados.slice(5)) await tg("deleteMessage", { chat_id: cq.message.chat.id, message_id: cq.message.message_id });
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
    if (corpo.callback_query) await botao(corpo.callback_query);
    // comando /desisti (so o dono, no grupo ou no privado)
    const msg = corpo.message;
    if (msg && String(msg.from?.id) === CHAT && [CHAT, GRUPO].includes(String(msg.chat?.id))
        && /^\/desisti(@\w+)?(\s|$)/i.test(String(msg.text ?? ""))) await comandoDesisti(msg);
    return new Response("ok");
  }

  // 2) Aviso do banco: vaga inscrita ou descartada pelo site.
  //    So age se o banco confirmar que a vaga saiu de "para avaliar" (chamada sem efeito caso contrario).
  if (corpo.tipo === "limpar" && typeof corpo.chave_unica === "string") {
    const c = await um(`garimpo_candidaturas?chave_unica=eq.${encodeURIComponent(corpo.chave_unica)}&select=status,repetida_de`);
    // juntada como repetida (no painel ou no Telegram): a mensagem da copia sai do grupo
    if (c?.repetida_de) await limpar(corpo.chave_unica, "repetida");
    else if (c && !PARA_AVALIAR.includes(c.status)) await limpar(corpo.chave_unica, ["descartada", "eliminada"].includes(c.status) ? c.status : "");
    return new Response("ok");
  }

  // "Não é" no painel: tira os botoes de repetida da mensagem (o resto fica)
  if (corpo.tipo === "sem_repetida" && typeof corpo.chave_unica === "string") {
    const chave = corpo.chave_unica;
    const aviso = await um(`telegram_mensagens?chave_unica=eq.${encodeURIComponent(chave)}&select=chat_id,message_id`);
    const v = await um(`garimpo_vagas?chave_unica=eq.${encodeURIComponent(chave)}&select=link,match_recomendacao`);
    if (aviso) {
      const fim = v?.match_recomendacao === "eliminado"
        ? { text: "⛔ Eliminar", callback_data: `elim:${chave}` } : { text: "🗑 Descartar", callback_data: `desc:${chave}` };
      const teclado = [...(v?.link ? [[{ text: "Ver vaga", url: v.link }]] : []),
        [{ text: "✅ Inscrito", callback_data: `insc:${chave}` }, fim]];
      await tg("editMessageReplyMarkup", { chat_id: aviso.chat_id, message_id: aviso.message_id, reply_markup: { inline_keyboard: teclado } });
    }
    return new Response("ok");
  }

  // 3) Vigia do pg_cron
  if (corpo.tipo === "vigia") return new Response(await vigia());

  // 4) Conferencia diaria (12h de Brasilia) das tarefas que nao sao coleta:
  //    resumo semanal (segunda) e atualizacao das listas de empresas (dia 1). Avisa se nao rodaram.
  if (corpo.tipo === "tarefas") return new Response(await conferirTarefas());

  return new Response("nada a fazer", { status: 400 });
}
