(function () {
    function initMascotaCondy() {
        const mascot = document.getElementById('condor-mascot-container');
        const condorImg = document.getElementById('condor-img');
        if (!mascot || !condorImg) return;

        condorImg.classList.add('condor-bounce');

        const totalFrames = 4;
        let currentFrame = 0;

        window.addEventListener('scroll', function () {
            const scrollTop = window.scrollY || document.documentElement.scrollTop;
            const maxScroll = document.documentElement.scrollHeight - document.documentElement.clientHeight;

            let scrollPercent = 0;
            if (maxScroll > 0) {
                scrollPercent = scrollTop / maxScroll;
            }

            let frameIndex = Math.floor(scrollPercent * totalFrames);
            if (frameIndex >= totalFrames) {
                frameIndex = totalFrames - 1;
            }
            if (frameIndex < 0) {
                frameIndex = 0;
            }

            if (frameIndex !== currentFrame) {
                currentFrame = frameIndex;
                condorImg.src = '/static/img/mascota/condor' + currentFrame + '.webp';
            }
        }, { passive: true });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initMascotaCondy);
    } else {
        initMascotaCondy();
    }
})();
