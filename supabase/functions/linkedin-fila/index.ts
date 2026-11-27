// Funcao "linkedin-fila": a unica porta do notebook (Acer) para o banco.
//  GET  -> vagas do LinkedIn aprovadas (filtro do garimpo) que o Acer ainda nao abriu
//  POST -> resultados do Acer: {"resultados":[{job_id, tipo, link, publicado_em, hora_fonte, modalidade, erro}]}
//          tipo: gupy | externa | easy_apply | desconhecida
//            gupy        -> vira registro minimo (e_gupy, sem descricao), fora de tudo
//            externa     -> grava link do botao + hora + modalidade
//            easy_apply  -> grava so hora + modalidade
//  POST {"aviso": ...} -> alerta no Telegram (login_expirado | botao_mudou | hora_mudou | erro_acer)
// Autenticacao: cabecalho x-acer-token = segredo ACER_TOKEN. O notebook nao tem chave do Supabase.

const ACER = Deno.env.get("ACER_TOKEN") ?? "";
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";
const TG_TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
const TG_CHAT = Deno.env.get("TELEGRAM_CHAT_ID") ?? "";

function sb(caminho: string, init: RequestInit = {}) {
  const h: Record<string, string> = {
    apikey: SB_KEY,
    "content-type": "application/json",
    ...(init.headers as Record<string, string> ?? {}),
  };
  if (SB_KEY.startsWith("eyJ")) h.Authorization = `Bearer ${SB_KEY}`;
  return fetch(`${SB_URL}/rest/v1/${caminho}`, { ...init, headers: h });
}

const json = (d: unknown, status = 200) =>
  new Response(JSON.stringify(d), { status, headers: { "content-type": "application/json" } });

async function avisar(tipo: string, texto: string, horas = 6) {
  if (!TG_TOKEN || !TG_CHAT) return false;
  const ult = await sb(`robo_alertas?tipo=eq.${tipo}&select=enviado_em`).then((x) => x.json()).catch(() => []);
  if (ult?.[0] && Date.now() - new Date(ult[0].enviado_em).getTime() < horas * 3600e3) return false;
  await fetch(`https://api.telegram.org/bot${TG_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: TG_CHAT, text: texto }),
  });
  await sb("robo_alertas?on_conflict=tipo", {
    method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
    body: JSON.stringify({ tipo, enviado_em: new Date().toISOString(), texto }),
  });
  return true;
}

Deno.serve(async (req) => {
  try {
    return await atender(req);
  } catch (e) {
    await avisar("funcao_linkedin_fila", `⚠️ Supabase: a funcao "linkedin-fila" deu erro.\n${String(e).slice(0, 300)}`)
      .catch(() => {});
    return json({ erro: "erro interno" }, 500);
  }
});

async function atender(req: Request): Promise<Response> {
  if (!ACER || req.headers.get("x-acer-token") !== ACER) return json({ erro: "nao autorizado" }, 401);

  if (req.method === "GET") {
    const desde = new Date(Date.now() - 7 * 864e5).toISOString();
    const r = await sb(
      "linkedin_vagas?select=job_id,link_linkedin,titulo,empresa" +
        "&passou_filtro=is.true&acer_lido_em=is.null&tentativas=lt.3" +
        `&encontrado_em=gte.${desde}&order=encontrado_em.desc&limit=40`,
    );
    return json(r.ok ? await r.json() : [], r.ok ? 200 : 500);
  }

  if (req.method !== "POST") return json({ erro: "metodo nao suportado" }, 405);
  let corpo: any = {};
  try { corpo = await req.json(); } catch { return json({ erro: "json invalido" }, 400); }

  if (typeof corpo.aviso === "string") {
    const n = (x: unknown) => (typeof x === "number" ? x : "?");
    const textos: Record<string, string> = {
      login_expirado: "⚠️ Notebook: o login do LinkedIn expirou. No Acer, rode:\n" +
        "cd ~/garimpo && uv run python linkedin_links.py --login",
      botao_mudou: `⚠️ Notebook: o botao "Candidatar-se" nao foi reconhecido em ${n(corpo.falhas)} de ` +
        `${n(corpo.total)} vagas. O formato do botao no LinkedIn pode ter mudado.`,
      hora_mudou: `⚠️ Notebook: a hora de publicacao nao foi encontrada em ${n(corpo.falhas)} de ` +
        `${n(corpo.total)} vagas. O formato da pagina logada pode ter mudado.`,
      erro_acer: `⚠️ Notebook: o robo do Acer deu erro e parou.\n${String(corpo.detalhe ?? "").slice(0, 300)}`,
    };
    const texto = textos[corpo.aviso];
    if (!texto) return json({ erro: "aviso desconhecido" }, 400);
    return json({ enviado: await avisar(`acer_${corpo.aviso}`, texto) });
  }

  const lista = Array.isArray(corpo.resultados) ? corpo.resultados.slice(0, 100) : [];
  let ok = 0;
  for (const r of lista) {
    const id = String(r.job_id ?? "").replace(/\D/g, "");
    if (!id) continue;
    const agora = new Date().toISOString();
    const link = typeof r.link === "string" && /^https?:\/\//.test(r.link) ? r.link.slice(0, 2000) : null;
    const dominio = link ? new URL(link).hostname.toLowerCase() : null;
    const hora = typeof r.publicado_em === "string" && !isNaN(Date.parse(r.publicado_em)) ? r.publicado_em : null;
    const extra = { publicado_em: hora, hora_fonte: hora ? (r.hora_fonte ?? null) : null,
                    modalidade: typeof r.modalidade === "string" ? r.modalidade.slice(0, 40) : null };
    let patch: Record<string, unknown>;
    if (r.tipo === "gupy" || (dominio && dominio.endsWith("gupy.io"))) {
      patch = { tipo_botao: "gupy", e_gupy: true, link_candidatura: link, dominio, descricao: null,
                acer_lido_em: agora, erro: null };
    } else if (r.tipo === "externa" && link) {
      patch = { tipo_botao: "externa", e_gupy: false, link_candidatura: link, dominio, ...extra,
                acer_lido_em: agora, erro: null };
    } else if (r.tipo === "easy_apply") {
      patch = { tipo_botao: "easy_apply", e_gupy: false, ...extra, acer_lido_em: agora, erro: null };
    } else {
      const atual = await sb(`linkedin_vagas?job_id=eq.${id}&select=tentativas`).then((x) => x.json());
      patch = { tentativas: (atual?.[0]?.tentativas ?? 0) + 1, tipo_botao: "desconhecida",
                erro: String(r.erro ?? "botao nao reconhecido").slice(0, 300) };
    }
    const u = await sb(`linkedin_vagas?job_id=eq.${id}`, {
      method: "PATCH", headers: { Prefer: "return=minimal" }, body: JSON.stringify(patch),
    });
    if (u.ok) ok++;
  }
  return json({ gravados: ok });
}
