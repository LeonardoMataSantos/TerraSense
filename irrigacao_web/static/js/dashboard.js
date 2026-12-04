const ctx = document.getElementById('graficoSolo').getContext('2d');

const corBroto = getComputedStyle(document.documentElement)
    .getPropertyValue('--cor-broto').trim() || '#7FB069';

const grafico = new Chart(ctx, {
    type: 'line',
    data: {
        labels: [],
        datasets: [{
            label: 'Umidade do Solo (%)',
            data: [],
            tension: 0.35,
            borderColor: corBroto,
            backgroundColor: 'rgba(127, 176, 105, 0.15)',
            fill: true,
            pointRadius: 3
        }]
    },
    options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
            y: { min: 0, max: 100 }
        },
        plugins: {
            legend: { display: false }
        }
    }
});

function formatarTempo(segundosTotais) {

    const segundos = Number(segundosTotais) || 0;

    const horas = Math.floor(segundos / 3600);
    const minutos = Math.floor((segundos % 3600) / 60);
    const segRestantes = Math.floor(segundos % 60);

    if (horas > 0) {
        return `${horas}h ${minutos}min`;
    }

    if (minutos > 0) {
        return `${minutos}min ${segRestantes}s`;
    }

    return `${segRestantes}s`;
}

function seSessaoExpirou(resposta) {

    if (resposta.status === 401) {

        window.location.href = '/login';
        return true;
    }

    return false;
}

async function atualizarDados() {

    try {

        const resposta = await fetch('/api/dados?t=' + Date.now());

        if (seSessaoExpirou(resposta)) return;

        const dados = await resposta.json();

        document.getElementById('temperatura').innerText =
            Number(dados.temperatura).toFixed(1) + '°C';

        const elSolo = document.getElementById('solo');
        const elSoloLegenda = document.getElementById('soloLegenda');

        if (dados.solo_valido) {

            elSolo.innerText = dados.solo + '%';
            elSolo.classList.remove('erro');
            elSoloLegenda.innerText = 'Sensor de solo';

        } else {

            elSolo.innerText = '--';
            elSolo.classList.add('erro');
            elSoloLegenda.innerText = 'Sensor fora da área monitorada';
        }

        document.getElementById('bomba').innerText = dados.bomba;

        document.getElementById('status').innerText = dados.status;

        document.getElementById('tempoIrrigando').innerText =
            formatarTempo(dados.tempo_irrigando_segundos);

        const nomesModo = {
            automatico: 'Automático',
            manual_ligar: 'Manual (ligar)',
            manual_desligar: 'Manual (desligar)',
            fuzzy: 'IA (Fuzzy)'
        };

        document.getElementById('modoLegenda').innerText =
            'Modo: ' + (nomesModo[dados.modo] || dados.modo);

        document.getElementById('modoAtualTexto').innerText =
            nomesModo[dados.modo] || dados.modo;

        atualizarBotoesModo(dados.modo);

        const pill = document.getElementById('pillStatus');

        pill.innerHTML = '<span class="ponto"></span> ' + dados.status;

        if (dados.status === 'Online') {
            pill.classList.remove('offline');
        } else {
            pill.classList.add('offline');
        }

    } catch (erro) {

        console.error('Erro ao atualizar cards:', erro);
    }
}

function atualizarBotoesModo(modo) {

    const botoes = {
        automatico: document.getElementById('btnAutomatico'),
        manual_ligar: document.getElementById('btnLigar'),
        manual_desligar: document.getElementById('btnDesligar'),
        fuzzy: document.getElementById('btnFuzzy')
    };

    Object.entries(botoes).forEach(([chave, botao]) => {

        if (chave === modo) {
            botao.classList.add('ativo');
        } else {
            botao.classList.remove('ativo');
        }
    });
}

function formatarPct(valor) {
    return Math.round((Number(valor) || 0) * 100) + '%';
}

async function atualizarFuzzy() {

    try {

        const resposta = await fetch('/api/fuzzy?t=' + Date.now());

        if (seSessaoExpirou(resposta)) return;

        const fz = await resposta.json();

        const blocoIndisponivel = document.getElementById('fuzzyIndisponivel');
        const blocoConteudo = document.getElementById('fuzzyConteudo');
        const tagModo = document.getElementById('fuzzyTagModo');

        if (!fz.disponivel) {

            blocoIndisponivel.style.display = '';
            blocoConteudo.style.display = 'none';
            tagModo.innerText = '';
            return;
        }

        blocoIndisponivel.style.display = 'none';
        blocoConteudo.style.display = '';

        tagModo.innerText = fz.modo_ativo
            ? '● controlando a bomba agora'
            : 'apenas monitorando (ative "IA (Fuzzy)" para controlar a bomba)';

        tagModo.classList.toggle('fuzzy-tag-ativa', !!fz.modo_ativo);

        const solo = fz.pertinencias_solo || {};
        document.getElementById('pSoloSeco').innerText = formatarPct(solo.seco);
        document.getElementById('barSoloSeco').style.width = formatarPct(solo.seco);

        document.getElementById('pSoloModerado').innerText = formatarPct(solo.moderado);
        document.getElementById('barSoloModerado').style.width = formatarPct(solo.moderado);

        document.getElementById('pSoloUmido').innerText = formatarPct(solo.umido);
        document.getElementById('barSoloUmido').style.width = formatarPct(solo.umido);

        const temp = fz.pertinencias_temperatura || {};
        document.getElementById('pTempBaixa').innerText = formatarPct(temp.baixa);
        document.getElementById('barTempBaixa').style.width = formatarPct(temp.baixa);

        document.getElementById('pTempMedia').innerText = formatarPct(temp.media);
        document.getElementById('barTempMedia').style.width = formatarPct(temp.media);

        document.getElementById('pTempAlta').innerText = formatarPct(temp.alta);
        document.getElementById('barTempAlta').style.width = formatarPct(temp.alta);

        const score = Number(fz.score) || 0;
        document.getElementById('fuzzyScore').innerText = score.toFixed(0);
        document.getElementById('fuzzyDecisaoTexto').innerText = fz.decisao || '--';
        document.getElementById('barFuzzyScore').style.width = score + '%';

    } catch (erro) {

        console.error('Erro ao atualizar decisão fuzzy:', erro);
    }
}

async function atualizarGrafico() {

    try {

        const resposta = await fetch('/api/historico?t=' + Date.now());

        if (seSessaoExpirou(resposta)) return;

        const historico = await resposta.json();

        const labels = [];
        const valores = [];

        historico.forEach(item => {

            const data = new Date(item.data);

            labels.push(data.toLocaleTimeString());
            valores.push(Number(item.solo));
        });

        grafico.data.labels = labels;
        grafico.data.datasets[0].data = valores;
        grafico.update();

        atualizarTabelaHistorico(historico);

    } catch (erro) {

        console.error('Erro ao atualizar gráfico:', erro);
    }
}

function atualizarTabelaHistorico(historico) {

    const corpo = document.getElementById('corpoHistorico');

    if (!historico.length) {

        corpo.innerHTML = '<tr><td colspan="4" class="vazio">Nenhuma leitura registrada ainda.</td></tr>';
        return;
    }

    const linhas = [...historico].reverse().slice(0, 10).map(item => {

        const data = new Date(item.data);
        const horario = data.toLocaleTimeString();

        return `
            <tr>
                <td>${horario}</td>
                <td>${item.solo}%</td>
                <td>${Number(item.temperatura).toFixed(1)}°C</td>
                <td>${item.bomba}</td>
            </tr>
        `;
    });

    corpo.innerHTML = linhas.join('');
}

async function definirModo(acao) {

    try {

        const resposta = await fetch('/controle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ acao })
        });

        if (seSessaoExpirou(resposta)) return;

        await atualizarDados();

    } catch (erro) {

        console.error('Erro ao definir modo:', erro);
    }
}

atualizarDados();
atualizarGrafico();
atualizarFuzzy();

setInterval(() => {

    atualizarDados();
    atualizarGrafico();
    atualizarFuzzy();

}, 2000);
