// Funcao "linkedin-fila": a unica porta do notebook (Acer) para o banco.
//  GET  -> vagas do LinkedIn aprovadas (filtro do garimpo) que o Acer ainda nao abriu
//  POST -> resultados do Acer: {"resultados":[{job_id, tipo, link, publicado_em, hora_fonte, modalidade, erro}]}
//          tipo: gupy | externa | easy_apply | desconhecida
//            gupy        -> vira registro minimo (e_gupy, sem descricao), fora de tudo
//            externa     -> grava link do botao + hora + modalidade
//            easy_apply  -> grava so hora + modalidade
//  POST {"aviso": ...} -> alerta no Telegram (login_expirado | botao_mudou | hora_mudou | erro_acer)
//  Etapa 1 no Acer (JobSpy sem login), POST {"acao": ...}:
//    marcador            -> devolve a ultima coleta valida do LinkedIn
//    marcar {valor}      -> grava a ultima coleta valida
//    existentes {ids}    -> ids ja completos no banco (eliminadas ou com descricao)
//    gravar {vagas, completar} -> grava vagas (completar=true atualiza as que existiam sem descricao)
//    alerta {tipo,texto,horas} / resolver {tipo,texto} -> Telegram (so tipos li_* e acer_*)
// Autenticacao: cabecalho x-acer-token = segredo ACER_TOKEN. O notebook nao tem chave do Supabase.

const ACER = Deno.env.get("ACER_TOKEN") ?? "";
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";
const TG_TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
// Grupo "Garimpo" no Telegram, com topicos (numeros nao sao segredo)
const GRUPO = Deno.env.get("TELEGRAM_GRUPO_ID") || "-1005893270047";
const TOPICO = { vagas: 2, emails: 4, robos: 6 };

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
  if (!TG_TOKEN) return false;
  const ult = await sb(`sistema_alertas?tipo=eq.${tipo}&select=enviado_em`).then((x) => x.json()).catch(() => []);
  if (ult?.[0] && Date.now() - new Date(ult[0].enviado_em).getTime() < horas * 3600e3) return false;
  await fetch(`https://api.telegram.org/bot${TG_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: GRUPO, message_thread_id: TOPICO.robos, text: texto }),
  });
  await sb("sistema_alertas?on_conflict=tipo", {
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

  if (typeof corpo.acao === "string") return await etapa1(corpo);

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

// ---------- Etapa 1 no Acer (JobSpy sem login) ----------
const COLUNAS = ["job_id", "titulo", "empresa", "cidade", "estado", "local_texto", "remoto", "publicado_dia",
  "descricao", "senioridade", "tipo_emprego", "funcao", "setores", "termos_busca", "consultas", "link_linkedin",
  "passou_filtro", "motivo_descarte", "link_publico", "dominio_publico", "e_gupy_publico", "botao_publico", "ha_quanto"];

async function tg(texto: string, silencioso = false) {
  if (!TG_TOKEN) return;
  await fetch(`https://api.telegram.org/bot${TG_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: GRUPO, message_thread_id: TOPICO.robos, text: texto, disable_notification: silencioso }),
  });
}

async function etapa1(c: any): Promise<Response> {
  if (c.acao === "marcador") {
    const r = await sb("sistema_estado?chave=eq.linkedin_ultima_coleta_ok&select=valor").then((x) => x.json());
    return json({ valor: r?.[0]?.valor ?? null });
  }
  if (c.acao === "marcar" && typeof c.valor === "string" && !isNaN(Date.parse(c.valor))) {
    const r = await sb("sistema_estado?on_conflict=chave", {
      method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
      body: JSON.stringify({ chave: "linkedin_ultima_coleta_ok", valor: c.valor, atualizado_em: new Date().toISOString() }),
    });
    return json({ ok: r.ok }, r.ok ? 200 : 500);
  }
  if (c.acao === "existentes" && Array.isArray(c.ids)) {
    const ids = c.ids.slice(0, 1000).map((x: unknown) => String(x).replace(/[^0-9]/g, "")).filter(Boolean);
    const ja: string[] = [];
    for (let i = 0; i < ids.length; i += 150) {
      const r = await sb(`linkedin_vagas?select=job_id&job_id=in.(${ids.slice(i, i + 150).join(",")})` +
        "&or=(passou_filtro.is.false,descricao.not.is.null)");
      if (!r.ok) return json({ erro: await r.text() }, 500);
      ja.push(...(await r.json()).map((l: any) => l.job_id));
    }
    return json({ ids: ja });
  }
  if (c.acao === "gravar" && Array.isArray(c.vagas)) {
    const linhas = c.vagas.slice(0, 200).map((v: any) =>
      Object.fromEntries(COLUNAS.map((k) => [k, v?.[k] ?? null])))
      .filter((v: any) => v.job_id && v.link_linkedin)
      .map((v: any) => ({ ...v, remoto: !!v.remoto, passou_filtro: v.passou_filtro !== false }));
    if (!linhas.length) return json({ gravados: 0 });
    const res = c.completar ? "merge-duplicates" : "ignore-duplicates";
    const r = await sb("linkedin_vagas?on_conflict=job_id", {
      method: "POST", headers: { Prefer: `resolution=${res},return=minimal` }, body: JSON.stringify(linhas),
    });
    return r.ok ? json({ gravados: linhas.length }) : json({ erro: await r.text() }, 500);
  }
  const tipo = String(c.tipo ?? "");
  if (!/^(li|acer)_[a-z_]{1,30}$/.test(tipo)) return json({ erro: "tipo invalido" }, 400);
  if (c.acao === "alerta") {
    const horas = Math.min(Math.max(Number(c.horas) || 6, 1), 24);
    return json({ enviado: await avisar(tipo, String(c.texto ?? "").slice(0, 600), horas) });
  }
  if (c.acao === "resolver") {
    const ult = await sb(`sistema_alertas?tipo=eq.${tipo}&select=tipo`).then((x) => x.json()).catch(() => []);
    if (!ult?.[0]) return json({ resolvido: false });
    await sb(`sistema_alertas?tipo=eq.${tipo}`, { method: "DELETE" });
    await tg(`✅ Resolvido: ${String(c.texto ?? "").slice(0, 300)}`, true);
    return json({ resolvido: true });
  }
  return json({ erro: "acao desconhecida" }, 400);
}
