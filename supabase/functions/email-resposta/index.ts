// Funcao "email-resposta" (Supabase Edge Function).
// Recebe do Google Apps Script cada e-mail com o marcador "garimpo" do Gmail e:
//  1) ignora se ja viu esse e-mail (message_id);
//  2) classifica com a Cloudflare Workers AI (plano gratuito) o que o e-mail diz
//     (confirmacao, teste, entrevista, proposta, recusa, outro) e qual candidatura e;
//     se a IA falhar, usa regras de palavras-chave;
//  3) grava em garimpo_emails e manda no Telegram uma sugestao com botoes
//     "Aplicar" / "Ignorar" (o toque e tratado pela funcao "telegram"). Nada muda sem o toque.
// Segredos (definidos pelo workflow "Supabase · Publicar funções"):
//  EMAIL_SEGREDO, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_AI_TOKEN, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, GARIMPO_SECRET_KEY
//  CLOUDFLARE_AI_MODELO (opcional; padrao abaixo, um modelo liberado no plano gratuito)

const SEGREDO = Deno.env.get("EMAIL_SEGREDO") ?? "";
const CF_CONTA = Deno.env.get("CLOUDFLARE_ACCOUNT_ID") ?? "";
const CF_TOKEN = Deno.env.get("CLOUDFLARE_AI_TOKEN") ?? "";
const CF_MODELO = Deno.env.get("CLOUDFLARE_AI_MODELO") || "@cf/google/gemma-4-26b-a4b-it";
const TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
// Grupo "Garimpo" no Telegram, com topicos (numeros nao sao segredo)
const GRUPO = Deno.env.get("TELEGRAM_GRUPO_ID") || "-1005893270047";
const TOPICO = { vagas: 2, emails: 4, robos: 6 };
// Avisos de e-mail por categoria (o topico antigo "emails", 4, nao recebe mais avisos)
const TOPICO_EMAIL: Record<string, number> = {
  teste: 438, entrevista: 438, proposta: 438,   // Testes e entrevistas
  confirmacao: 439,                             // Confirmacoes
  recusa: 440,                                  // Nao avancou
};
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";

const NOME_STATUS: Record<string, string> = {
  nova: "Para avaliar", aprovada: "Quero me inscrever", inscrita: "Inscrito", em_analise: "Em análise",
  case: "Teste", entrevista: "Entrevista", proposta: "Proposta", contratado: "Contratado",
  descartada: "Descartada", eliminada: "Eliminada", reprovado: "Não avançou", sem_retorno: "Sem retorno",
};
const ETAPA: Record<string, number> = { nova: 0, descartada: 0, eliminada: 0, aprovada: 1, inscrita: 2, reprovado: 2, sem_retorno: 2,
  em_analise: 3, case: 4, entrevista: 4, proposta: 5, contratado: 6 };
const CATEGORIAS: Record<string, { nome: string; status: string | null; icone: string }> = {
  confirmacao: { nome: "Confirmação de inscrição", status: "em_analise", icone: "📨" },
  teste: { nome: "Teste / case", status: "case", icone: "📝" },
  entrevista: { nome: "Convite para entrevista", status: "entrevista", icone: "🗓" },
  proposta: { nome: "Proposta", status: "proposta", icone: "🎉" },
  recusa: { nome: "Não avançou", status: "reprovado", icone: "🔴" },
  outro: { nome: "Outro assunto", status: null, icone: "✉️" },
};
const SINAL_PROCESSO = /candidat|inscri[cç]|processo seletivo|selecao|entrevista|teste|case|desafio|proposta|retorno|feedback|etapa|agendad|parabens|infelizmente|interview|application|applying|assessment|offer|next steps|unfortunately/;
const ATIVAS = ["nova", "aprovada", "inscrita", "em_analise", "case", "entrevista", "proposta"];
const GENERICAS = new Set(["empresa", "confidencial", "ltda", "grupo", "brasil", "brazil", "servicos", "comercio",
  "industria", "tecnologia", "solucoes", "consultoria", "banco", "holding", "participacoes"]);

const esc = (s: string) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const norm = (s: string) => String(s ?? "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();

function sb(caminho: string, init: RequestInit = {}) {
  const h: Record<string, string> = { apikey: SB_KEY, "content-type": "application/json",
    ...(init.headers as Record<string, string> ?? {}) };
  if (SB_KEY.startsWith("eyJ")) h.Authorization = `Bearer ${SB_KEY}`;
  return fetch(`${SB_URL}/rest/v1/${caminho}`, { ...init, headers: h });
}

async function tg(metodo: string, corpo: Record<string, unknown>) {
  const r = await fetch(`https://api.telegram.org/bot${TOKEN}/${metodo}`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(corpo) });
  return await r.json();
}

type Cand = { chave_unica: string; status: string; titulo: string; empresa: string; plataforma: string; pontos: number };

// Candidaturas em andamento, com pontuacao por nome da empresa / titulo citados no e-mail.
async function candidatas(texto: string, marcador = ""): Promise<Cand[]> {
  const r = await sb(`garimpo_candidaturas?select=chave_unica,status,atualizado_em&status=in.(${ATIVAS.join(",")})`
    + `&order=atualizado_em.desc&limit=600`);
  const cands = r.ok ? await r.json() : [];
  if (!cands.length) return [];
  const vagas: Record<string, any> = {};
  for (let i = 0; i < cands.length; i += 150) {
    const chaves = cands.slice(i, i + 150).map((c: any) => `"${c.chave_unica}"`).join(",");
    const rv = await sb(`garimpo_vagas?select=chave_unica,titulo,empresa,plataforma&chave_unica=in.(${encodeURIComponent(chaves)})`);
    for (const v of (rv.ok ? await rv.json() : [])) vagas[v.chave_unica] = v;
  }
  const t = norm(texto);
  // pista da empresa: so marcadores Emprego/Empresas/<Empresa> (Plataformas/… nao diz a empresa).
  // Peso moderado: alguns filtros juntam remetentes de varias empresas (ex.: SuccessFactors em "B3").
  const empresaMarcador = marcador.startsWith("Emprego/Empresas/") ? marcador.split("/").pop() ?? "" : "";
  const marca = (norm(empresaMarcador).match(/[a-z0-9]{3,}/g) ?? []).filter((w) => !GENERICAS.has(w));
  return cands.filter((c: any) => vagas[c.chave_unica]).map((c: any) => {
    const v = vagas[c.chave_unica];
    let pontos = 0;
    for (const w of norm(v.empresa).match(/[a-z0-9]{4,}/g) ?? []) if (!GENERICAS.has(w) && t.includes(w)) pontos += 3;
    for (const w of norm(v.titulo).match(/[a-z0-9]{5,}/g) ?? []) if (t.includes(w)) pontos += 1;
    if (t.includes(norm(v.plataforma))) pontos += 1;
    // marcador do Gmail com o nome da empresa (ex.: Emprego/Empresas/Ambev) vale mais que o texto
    if (marca.length && marca.every((w) => norm(v.empresa).includes(w))) pontos += 4;
    if (["inscrita", "em_analise", "case", "entrevista", "proposta"].includes(c.status)) pontos += 1; // ja inscrito
    return { chave_unica: c.chave_unica, status: c.status, titulo: v.titulo, empresa: v.empresa, plataforma: v.plataforma, pontos };
  }).sort((a: Cand, b: Cand) => b.pontos - a.pontos);
}

// Plano B sem IA: palavras-chave.
function porRegras(texto: string): string {
  const t = norm(texto);
  if (/proposta (de trabalho|salarial)|carta proposta|offer letter|temos o prazer de oferecer/.test(t)) return "proposta";
  if (/nao (seguiremos|vamos seguir|avancara|foi selecionad)|outro candidato|optamos por|seguir com outros|encerrad[oa] (o|a) processo|unfortunately|not (moving|move) forward/.test(t)) return "recusa";
  if (/entrevista|bate[- ]papo|conversa com|agendar (um|uma)|interview|google meet|teams\.microsoft|zoom\.us/.test(t)) return "entrevista";
  if (/teste|case|desafio|assessment|avaliacao (tecnica|online)|prova/.test(t)) return "teste";
  if (/recebemos (sua|a sua) (candidatura|inscricao)|candidatura (foi )?(recebida|enviada|registrada)|inscricao (realizada|confirmada)|application (received|submitted)|thank you for applying/.test(t)) return "confirmacao";
  return "outro";
}

async function porIA(email: { de: string; assunto: string; corpo: string }, lista: Cand[]) {
  if (!CF_CONTA || !CF_TOKEN) return null;
  const opcoes = lista.map((c, i) => `${i + 1}. ${c.titulo} — ${c.empresa} (${c.plataforma})`).join("\n") || "(nenhuma)";
  const prompt = `Você lê e-mails de processos seletivos de um candidato e responde SÓ com JSON.
Categorias: "confirmacao" (recebemos sua inscrição), "teste" (teste, case, desafio), "entrevista" (convite ou agendamento),
"proposta" (oferta), "recusa" (não seguiu no processo), "outro" (newsletter, vagas sugeridas, marketing, qualquer outra coisa).
Candidaturas possíveis:
${opcoes}

E-mail:
De: ${email.de}${email.marcador ? `\nPasta do Gmail (pista, pode estar errada): ${email.marcador}` : ""}
Assunto: ${email.assunto}
Texto: ${email.corpo.slice(0, 4000)}

Responda exatamente: {"categoria": "...", "candidatura": <número da lista ou 0 se não der para saber>, "motivo": "<até 20 palavras em português>"}`;
  try {
    const r = await fetch(`https://api.cloudflare.com/client/v4/accounts/${CF_CONTA}/ai/run/${CF_MODELO}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${CF_TOKEN}`, "content-type": "application/json" },
      body: JSON.stringify({ messages: [{ role: "user", content: prompt }], max_tokens: 400, temperature: 0,
        // o Gemma 4 "pensa" antes de responder e gastava todos os tokens nisso; desligado, responde direto
        chat_template_kwargs: { enable_thinking: false } }),
    });
    const j = await r.json();
    if (!r.ok || !j.success) return null;
    const res = j.result ?? {};
    const texto = String(res.response ?? res.choices?.[0]?.message?.content ?? "");
    const m = texto.match(/\{[\s\S]*\}/);
    if (!m) return null;
    const o = JSON.parse(m[0]);
    const categoria = CATEGORIAS[o.categoria] ? o.categoria : "outro";
    const idx = Number(o.candidatura) || 0;
    return { categoria, cand: idx >= 1 && idx <= lista.length ? lista[idx - 1] : null, motivo: String(o.motivo ?? "").slice(0, 200) };
  } catch {
    return null;
  }
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("ok");
  if (!SEGREDO || req.headers.get("x-garimpo-segredo") !== SEGREDO) return new Response("nao autorizado", { status: 401 });
  let e: any;
  try { e = await req.json(); } catch { return new Response("json invalido", { status: 400 }); }
  const email = { id: String(e.message_id ?? ""), de: String(e.de ?? ""), assunto: String(e.assunto ?? ""),
    corpo: String(e.corpo ?? ""), data: e.data ? String(e.data) : null, marcador: String(e.marcador ?? "") };
  if (!email.id) return new Response("sem message_id", { status: 400 });

  // ja processado?
  const ja = await sb(`garimpo_emails?select=id&message_id=eq.${encodeURIComponent(email.id)}`);
  if (ja.ok && (await ja.json()).length) return new Response("ja processado");

  const texto = `${email.de}\n${email.assunto}\n${email.corpo.slice(0, 6000)}`;
  const todas = await candidatas(texto, email.marcador);
  const lista = todas.slice(0, 15);
  // so vai para a IA o que tem cara de processo seletivo; o resto e "outro assunto" (sem aviso, sem gastar cota)
  const temSinal = SINAL_PROCESSO.test(norm(`${email.assunto}\n${email.corpo.slice(0, 6000)}`));
  let origem = temSinal ? "ia" : "filtro";
  let r = temSinal ? await porIA(email, lista)
    : { categoria: "outro", cand: null, motivo: "Sem sinal de processo seletivo." };
  if (!r) {
    origem = "regras";
    const unica = todas.length && todas[0].pontos >= 4 && (todas.length < 2 || todas[1].pontos < todas[0].pontos) ? todas[0] : null;
    r = { categoria: porRegras(texto), cand: unica, motivo: "Classificado por palavras-chave (IA indisponível)." };
  }
  const cat = CATEGORIAS[r.categoria];
  let sugerido: string | null = r.cand && cat.status ? cat.status : null;
  if (sugerido && r.cand) {
    const atual = r.cand.status;
    // nunca sugere voltar etapa (exceto "nao avancou") nem repetir a atual
    if (sugerido === atual || (sugerido !== "reprovado" && (ETAPA[sugerido] ?? 0) <= (ETAPA[atual] ?? 0))) sugerido = null;
  }
  const situacao = sugerido ? "pendente" : "sem_acao";

  const ins = await sb("garimpo_emails", {
    method: "POST", headers: { Prefer: "return=representation,resolution=ignore-duplicates" },
    body: JSON.stringify([{ message_id: email.id, recebido_em: email.data, remetente: email.de.slice(0, 300),
      assunto: email.assunto.slice(0, 500), trecho: email.corpo.slice(0, 1500), categoria: r.categoria,
      motivo: r.motivo, chave_unica: r.cand?.chave_unica ?? null, status_sugerido: sugerido, situacao, origem }]),
  });
  const linha = ins.ok ? (await ins.json())[0] : null;
  if (!linha) return new Response("ja processado");   // corrida: outra chamada gravou primeiro
  if (r.categoria === "outro") return new Response("ok (outro assunto, sem aviso)");

  const partes = [`${cat.icone} <b>${esc(cat.nome)}</b>`,
    `<b>De:</b> ${esc(email.de)}`, `<b>Assunto:</b> ${esc(email.assunto)}`];
  if (r.cand) partes.push(`<b>Vaga:</b> ${esc(r.cand.titulo)} — ${esc(r.cand.empresa)}\n<b>Situação atual:</b> ${esc(NOME_STATUS[r.cand.status] ?? r.cand.status)}`);
  else partes.push("<i>Não identifiquei a vaga — atualize pelo painel, se for o caso.</i>");
  if (r.motivo) partes.push(`<i>${esc(r.motivo)}</i>`);
  const botoes: any[] = sugerido
    ? [[{ text: `✅ Mover para ${NOME_STATUS[sugerido]}`, callback_data: `eml:${linha.id}` },
        { text: "Ignorar", callback_data: `emli:${linha.id}` }]]
    : [];
  // linha final: "Desisti" (vaga em analise, callback "ds:<chave>", limite de 64 bytes) e "Visto" (some do grupo)
  const fim: any[] = [];
  if (r.cand && ["aprovada", "inscrita", "em_analise"].includes(r.cand.status) && `ds:${r.cand.chave_unica}`.length <= 64)
    fim.push({ text: "🚪 Desisti", callback_data: `ds:${r.cand.chave_unica}` });
  fim.push({ text: "✔ Visto", callback_data: `emv:${linha.id}` });
  botoes.push(fim);
  const m = await tg("sendMessage", { chat_id: GRUPO, message_thread_id: TOPICO_EMAIL[r.categoria] ?? TOPICO.robos, parse_mode: "HTML", text: partes.join("\n"),
    disable_web_page_preview: true, ...(botoes.length ? { reply_markup: { inline_keyboard: botoes } } : {}) });
  if (m.ok) {
    await sb(`garimpo_emails?id=eq.${linha.id}`, { method: "PATCH", headers: { Prefer: "return=minimal" },
      body: JSON.stringify({ telegram_message_id: m.result.message_id }) });
  }
  return new Response("ok");
});
