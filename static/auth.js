
    (function () {
      const tabLogin = document.getElementById('tab-login');
      const tabRegister = document.getElementById('tab-register');
      const panelLogin = document.getElementById('panel-login');
      const panelRegister = document.getElementById('panel-register');
      const leftWing = document.getElementById('auth-left-wing');
      let mobileCollapseTimer = null;

      function switchTab(mode) {
        if (mobileCollapseTimer) {
          clearTimeout(mobileCollapseTimer);
          mobileCollapseTimer = null;
        }
        if (mode === 'login') {
          tabLogin.className = 'rounded-sm bg-dark-primary-container text-dark-on-primary-container py-gutter-xs font-label text-label-md sm:text-label-lg transition-colors duration-state-change';
          tabRegister.className = 'rounded-sm text-dark-on-surface-variant hover:text-dark-on-surface py-gutter-xs font-label text-label-md sm:text-label-lg transition-colors duration-state-change';
          tabLogin.setAttribute('aria-selected', 'true');
          tabRegister.setAttribute('aria-selected', 'false');
          panelLogin.classList.remove('hidden');
          panelRegister.classList.add('hidden');
          if (leftWing) {
            leftWing.classList.remove('hidden', 'wing-detached', 'wing-detached-mobile');
            void leftWing.offsetWidth;
            leftWing.classList.add(window.innerWidth < 768 ? 'wing-attached-mobile' : 'wing-attached');
          }
        } else {
          tabRegister.className = 'rounded-sm bg-dark-primary-container text-dark-on-primary-container py-gutter-xs font-label text-label-md sm:text-label-lg transition-colors duration-state-change';
          tabLogin.className = 'rounded-sm text-dark-on-surface-variant hover:text-dark-on-surface py-gutter-xs font-label text-label-md sm:text-label-lg transition-colors duration-state-change';
          tabRegister.setAttribute('aria-selected', 'true');
          tabLogin.setAttribute('aria-selected', 'false');
          panelRegister.classList.remove('hidden');
          panelLogin.classList.add('hidden');
          if (leftWing) {
            leftWing.classList.remove('hidden', 'wing-attached', 'wing-attached-mobile', 'wing-detached', 'wing-detached-mobile');
            void leftWing.offsetWidth;
            leftWing.classList.add(window.innerWidth < 768 ? 'wing-detached-mobile' : 'wing-detached');
          }
          // در موبایل پس از افتادن کامل نیمه پایین، فضای خالی زیر فرم جمع می‌شود؛ در دسکتاپ جای خالی سمت چپ باز می‌ماند تا شطرنجی پس‌زمینه دیده شود
          if (window.innerWidth < 768) {
            mobileCollapseTimer = setTimeout(() => {
              if (leftWing) leftWing.classList.add('hidden');
            }, 820);
          }
        }
      }

      tabLogin.addEventListener('click', () => switchTab('login'));
      tabRegister.addEventListener('click', () => switchTab('register'));

      // اعتبارسنجی الزامی بودن اکانت اول Chess.com هنگام ثبت‌نام
      const regChess1 = document.getElementById('reg-chess-1');
      const regChess2 = document.getElementById('reg-chess-2');
      const regChess3 = document.getElementById('reg-chess-3');
      const regChessError = document.getElementById('reg-chess-error');

      if (panelRegister && regChess1) {
        regChess1.addEventListener('input', () => {
          if (regChess1.value.trim()) {
            regChess1.classList.remove('border-dark-error');
            if (regChessError) regChessError.classList.add('hidden');
          }
        });

        panelRegister.addEventListener('submit', (e) => {
          
          const c1 = regChess1.value.trim();
          if (!c1) {
            regChess1.classList.add('border-dark-error');
            if (regChessError) regChessError.classList.remove('hidden');
            regChess1.focus();
            return;
          }
          
          
        });
      }

      if (new URLSearchParams(window.location.search).get('mode') === 'register') {
        switchTab('register');
      }

      function bindPassToggle(btnId, inputId) {
        const btn = document.getElementById(btnId);
        const inp = document.getElementById(inputId);
        if (!btn || !inp) return;
        btn.addEventListener('click', () => {
          const isPass = inp.type === 'password';
          inp.type = isPass ? 'text' : 'password';
          btn.querySelector('span').textContent = isPass ? 'visibility_off' : 'visibility';
        });
      }

      bindPassToggle('toggle-login-pass', 'login-password');
      bindPassToggle('toggle-reg-pass', 'reg-password');
    })();
  