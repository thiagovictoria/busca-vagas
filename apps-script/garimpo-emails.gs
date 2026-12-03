/**
 * garimpo · respostas de recrutadores (Google Apps Script, roda na sua conta Google, sem custo).
 *
 * A cada 5 minutos procura no Gmail e-mails NOVOS nos seus marcadores de emprego e envia cada um para a funcao
 * "email-resposta" do Supabase, que classifica (Cloudflare Workers AI) e manda a sugestao no Telegram.
 * So le os marcadores abaixo (MARCADORES): todos os submarcadores de cada um (ex.: Emprego/Empresas/Ambev)
 * e o marcador "garimpo" (para marcar a mao um e-mail que nao caiu em nenhum deles).
 * O nome do submarcador (ex.: "Ambev") vai junto, para ajudar a achar a vaga certa.
 *
 * Configuracao (uma vez):
 *  1. Configuracoes do projeto (engrenagem) > Propriedades do script > adicionar:
 *       SEGREDO = o mesmo valor do secret EMAIL_SEGREDO do GitHub
 *  2. Selecione a funcao "instalar" e clique em Executar (autorize o acesso ao Gmail).
 *  3. Para testar na hora: selecione "verificarEmails" e Executar.
 */

const URL_FUNCAO = 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/email-resposta';
const MARCADORES = ['Emprego/Empresas', 'Emprego/Empregador'];   // pais: leio todos os submarcadores
const MARCADOR_MANUAL = 'garimpo';
const MAX_POR_VEZ = 30;          // e-mails por execucao
const DIAS_INICIAIS = 2;         // na primeira vez, olha so os ultimos 2 dias

function verificarEmails() {
  const props = PropertiesService.getScriptProperties();
  const segredo = props.getProperty('SEGREDO');
  if (!segredo) throw new Error('Falta a propriedade do script SEGREDO (veja o topo do arquivo).');

  const ultimo = Number(props.getProperty('ULTIMO') || 0);   // data (ms) do ultimo e-mail enviado com sucesso
  const desde = ultimo ? Math.floor(ultimo / 1000) - 3600 : Math.floor((Date.now() - DIAS_INICIAIS * 864e5) / 1000);
  const eu = (Session.getEffectiveUser().getEmail() || '').toLowerCase();

  // marcadores a ler: o manual + todos os submarcadores dos pais em MARCADORES
  const nomes = [MARCADOR_MANUAL];
  GmailApp.getUserLabels().forEach(function (l) {
    const n = l.getName();
    if (MARCADORES.some(function (p) { return n === p || n.indexOf(p + '/') === 0; })) nomes.push(n);
  });
  const vistos = {};
  const mensagens = [];
  for (let i = 0; i < nomes.length; i += 20) {          // busca em lotes (limite de tamanho da busca do Gmail)
    const consulta = '(' + nomes.slice(i, i + 20).map(function (n) { return 'label:' + paraBusca(n); }).join(' OR ')
      + ') after:' + desde;
    GmailApp.search(consulta, 0, MAX_POR_VEZ).forEach(function (t) {
      const marcador = marcadorDaEmpresa(t, nomes);
      t.getMessages().forEach(function (m) {
        const quando = m.getDate().getTime();
        const de = m.getFrom() || '';
        if (quando <= ultimo || vistos[m.getId()]) return;      // ja enviado / repetido
        if (eu && de.toLowerCase().indexOf(eu) >= 0) return;     // e-mail enviado por voce
        vistos[m.getId()] = true;
        mensagens.push({ m: m, marcador: marcador });
      });
    });
  }
  mensagens.sort(function (a, b) { return a.m.getDate() - b.m.getDate(); });

  let maior = ultimo;
  for (let i = 0; i < mensagens.length; i++) {
    const m = mensagens[i].m;
    const resp = UrlFetchApp.fetch(URL_FUNCAO, {
      method: 'post',
      contentType: 'application/json',
      headers: { 'x-garimpo-segredo': segredo },
      payload: JSON.stringify({
        message_id: m.getId(),
        de: m.getFrom(),
        assunto: m.getSubject(),
        data: m.getDate().toISOString(),
        corpo: (m.getPlainBody() || '').slice(0, 8000),
        marcador: mensagens[i].marcador,
      }),
      muteHttpExceptions: true,
    });
    const codigo = resp.getResponseCode();
    if (codigo >= 200 && codigo < 300) {
      maior = Math.max(maior, m.getDate().getTime());
    } else {
      console.error('Falhou (' + codigo + '): ' + m.getSubject() + ' -> ' + resp.getContentText().slice(0, 200));
      break;   // tenta de novo na proxima execucao, a partir deste e-mail
    }
  }
  props.setProperty('ULTIMO', String(maior));
  console.log(mensagens.length + ' e-mail(s) novo(s) em ' + nomes.length + ' marcadores.');
}

/** Nome do marcador como a busca do Gmail entende: minusculo, espacos e barras viram hifen. */
function paraBusca(nome) {
  return nome.toLowerCase().replace(/[\s\/&]+/g, '-');
}

/** Ultima parte do submarcador da conversa (ex.: "Emprego/Empresas/Ambev" -> "Ambev"), se houver. */
function marcadorDaEmpresa(thread, nomes) {
  const da = thread.getLabels().map(function (l) { return l.getName(); })
    .filter(function (n) { return nomes.indexOf(n) >= 0 && n !== MARCADOR_MANUAL; });
  if (!da.length) return '';
  const partes = da[0].split('/');
  return partes[partes.length - 1];
}

/** Cria (ou recria) o gatilho de 5 em 5 minutos. */
function instalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  ScriptApp.newTrigger('verificarEmails').timeBased().everyMinutes(5).create();
  if (!GmailApp.getUserLabelByName(MARCADOR_MANUAL)) GmailApp.createLabel(MARCADOR_MANUAL);
  console.log('Pronto: verificarEmails roda a cada 5 minutos (marcadores: ' + MARCADORES.join(', ')
    + ' e "' + MARCADOR_MANUAL + '").');
}

/** Para tudo (remove o gatilho). */
function desinstalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  console.log('Gatilho removido.');
}
