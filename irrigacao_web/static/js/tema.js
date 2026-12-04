(function () {

    const CHAVE = 'terrasense-tema';

    function temaAtual() {
        return document.documentElement.getAttribute('data-theme') || 'dark';
    }

    function aplicarIcone(botao, tema) {

        if (!botao) return;

        botao.textContent = tema === 'dark' ? '🌙' : '☀️';
    }

    function alternarTema() {

        const novoTema = temaAtual() === 'dark' ? 'light' : 'dark';

        document.documentElement.setAttribute('data-theme', novoTema);
        localStorage.setItem(CHAVE, novoTema);

        document.querySelectorAll('.btn-tema').forEach(botao => aplicarIcone(botao, novoTema));
    }

    document.addEventListener('DOMContentLoaded', () => {

        document.querySelectorAll('.btn-tema').forEach(botao => {

            aplicarIcone(botao, temaAtual());
            botao.addEventListener('click', alternarTema);
        });
    });

})();
