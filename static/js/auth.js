(() => {
  'use strict';

  const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  const NAME_ALLOWED_RE = /^[\p{L}\p{M} .'-’]+$/u;
  const NAME_HAS_LETTER_RE = /\p{L}/u;
  const NAME_INVALID_CHAR_RE = /[^\p{L}\p{M} .'-’]/u;
  const PHONE_ALLOWED_RE = /^\+?[0-9(][0-9\s().-]*$/;
  const PHONE_INVALID_CHAR_RE = /[^0-9+().\s-]/;

  // Add small, self-contained styles so field feedback is visible without
  // requiring changes to the site's existing stylesheet.
  if (!document.getElementById('spotback-auth-validation-styles')) {
    const style = document.createElement('style');
    style.id = 'spotback-auth-validation-styles';
    style.textContent = `
      .auth-field { display: grid; gap: .35rem; margin-block: .65rem; }
      .auth-field-error { display: block; min-height: 0; color: #f87171; font-size: .82rem; }
      .auth-field-error:empty { display: none; }
      .auth-input-invalid { border-color: #ef4444 !important; outline-color: #ef4444 !important; }
      .auth-input-valid { border-color: #22c55e !important; }
      .auth-form-error { color: #f87171; margin-block: .5rem; }
      .auth-form-error:empty { display: none; }
      .auth-field [data-toggle] { max-width: 100%; }
      .auth-password-toggle { margin-top: .3rem; }
      .auth-password-strength { display: block; color: var(--muted, #94a3b8); font-size: .82rem; }
      .auth-terms .row { align-items: flex-start; gap: .5rem; }
      .auth-submit-loading { opacity: .7; cursor: wait; }
    `;
    document.head.appendChild(style);
  }

  // Preserve the existing Show/Hide control and password-strength feedback.
  document.querySelectorAll('input[data-toggle]').forEach((input) => {
    if (input.dataset.toggleReady === 'true') return;
    input.dataset.toggleReady = 'true';

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn ghost sm auth-password-toggle';
    button.textContent = 'Show';
    button.setAttribute('aria-label', `Show ${input.name.replaceAll('_', ' ')}`);
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => {
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      button.textContent = show ? 'Hide' : 'Show';
      button.setAttribute('aria-pressed', String(show));
      button.setAttribute('aria-label', `${show ? 'Hide' : 'Show'} ${input.name.replaceAll('_', ' ')}`);
      input.focus();
    });
    input.insertAdjacentElement('afterend', button);

    if (input.hasAttribute('data-strength')) {
      const meter = document.createElement('small');
      meter.className = 'auth-password-strength';
      meter.setAttribute('aria-live', 'polite');
      button.insertAdjacentElement('afterend', meter);
      input.addEventListener('input', () => {
        const value = input.value;
        let score = 0;
        if (value.length >= 8) score++;
        if (value.length >= 12) score++;
        if (/[a-z]/.test(value) && /[A-Z]/.test(value)) score++;
        if (/\d/.test(value)) score++;
        if (/[^A-Za-z0-9]/.test(value)) score++;
        meter.textContent = value
          ? `Password strength: ${['Very weak', 'Weak', 'Fair', 'Good', 'Strong', 'Very strong'][score]}`
          : '';
      });
    }
  });

  function fieldError(form, name) {
    return form.querySelector(`[data-error-for="${name}"]`);
  }

  function setError(form, input, message) {
    const error = fieldError(form, input.name);
    if (error) error.textContent = message || '';
    input.classList.toggle('auth-input-invalid', Boolean(message));
    input.classList.toggle('auth-input-valid', !message && (input.value.trim() || input.type === 'checkbox'));
    input.setAttribute('aria-invalid', String(Boolean(message)));
    return !message;
  }

  function validateField(form, input, isRegister) {
    const value = input.type === 'checkbox' ? input.checked : input.value.trim();
    let message = '';

    if (input.name === 'full_name' && isRegister) {
      if (!value) message = 'Please enter your full name.';
      else if (String(value).length > 120) message = 'Name must be 120 characters or fewer.';
      else if (!NAME_ALLOWED_RE.test(String(value)) || !NAME_HAS_LETTER_RE.test(String(value))) {
        message = 'Use letters only. Spaces, hyphens, apostrophes and periods are allowed; numbers are not.';
      }
    } else if (input.name === 'email') {
      if (!value) message = 'Please enter your email.';
      else if (!EMAIL_RE.test(String(value))) message = 'Please enter a valid email address.';
      else if (String(value).length > 255) message = 'Email must be 255 characters or fewer.';
    } else if (input.name === 'phone' && isRegister) {
      // Phone is optional; if supplied, require 7–15 digits and allow common formatting only.
      if (value && (String(value).length > 30 || !PHONE_ALLOWED_RE.test(String(value)) ||
          (String(value).match(/\(/g) || []).length !== (String(value).match(/\)/g) || []).length)) {
        message = 'Use only digits, an optional leading +, spaces, hyphens or balanced parentheses. Letters are not allowed.';
      } else if (value) {
        const digitCount = String(value).replace(/\D/g, '').length;
        if (digitCount < 7 || digitCount > 15) message = 'Phone number must contain 7–15 digits.';
      }
    } else if (input.name === 'password') {
      if (!value) message = 'Please enter your password.';
      else if (isRegister && String(value).length < 8) message = 'Password must be at least 8 characters.';
    } else if (input.name === 'confirm_password' && isRegister) {
      const password = form.querySelector('[name="password"]');
      if (!value) message = 'Please confirm your password.';
      else if (password && input.value !== password.value) message = 'Passwords do not match.';
    } else if (input.name === 'terms' && isRegister && !value) {
      message = 'You must accept the terms and privacy policy.';
    }

    return setError(form, input, message);
  }

  document.querySelectorAll('form').forEach((form) => {
    const email = form.querySelector('[name="email"]');
    const password = form.querySelector('[name="password"]');
    if (!email || !password) return;

    const isRegister = Boolean(form.querySelector('[name="confirm_password"]'));
    form.dataset.authForm = isRegister ? 'register' : (form.dataset.authForm || 'login');
    const fields = isRegister
      ? ['full_name', 'email', 'phone', 'password', 'confirm_password', 'terms']
          .map((name) => form.querySelector(`[name="${name}"]`)).filter(Boolean)
      : [email, password];

    fields.forEach((input) => {
      if (isRegister && input.name === 'full_name') {
        const rejectInvalidNameCharacters = (text) => {
          if (text && NAME_INVALID_CHAR_RE.test(text)) {
            setError(form, input, 'Use letters only. Numbers and symbols are not allowed.');
            return true;
          }
          return false;
        };
        // Prevent numeric/symbol characters from being inserted by typing.
        input.addEventListener('beforeinput', (event) => {
          if (event.data && event.inputType && event.inputType.startsWith('insert')) {
            if (rejectInvalidNameCharacters(event.data)) event.preventDefault();
          }
        });
        // Apply the same protection to pasted text.
        input.addEventListener('paste', (event) => {
          const pasted = event.clipboardData ? event.clipboardData.getData('text') : '';
          if (rejectInvalidNameCharacters(pasted)) event.preventDefault();
        });
      }

      if (isRegister && input.name === 'phone') {
        const rejectPhoneLetters = (text) => {
          if (text && PHONE_INVALID_CHAR_RE.test(text)) {
            setError(form, input, 'Phone number can contain digits only. Formatting characters +, spaces, hyphens and parentheses are allowed.');
            return true;
          }
          return false;
        };
        // Block alphabetic/symbol characters during typing where supported.
        input.addEventListener('beforeinput', (event) => {
          if (event.data && event.inputType && event.inputType.startsWith('insert')) {
            if (rejectPhoneLetters(event.data)) event.preventDefault();
          }
        });
        // Block invalid characters pasted into the phone field.
        input.addEventListener('paste', (event) => {
          const pasted = event.clipboardData ? event.clipboardData.getData('text') : '';
          if (rejectPhoneLetters(pasted)) event.preventDefault();
        });
        // Sanitize autofill, drag/drop and mobile keyboards that bypass beforeinput.
        input.addEventListener('input', () => {
          const cleaned = input.value.replace(/[^0-9+().\s-]/g, '');
          if (cleaned !== input.value) input.value = cleaned;
          if (fieldError(form, input.name)?.textContent) validateField(form, input, true);
        });
      }

      const eventName = input.type === 'checkbox' ? 'change' : 'input';
      input.addEventListener(eventName, () => {
        const error = fieldError(form, input.name);
        if ((error && error.textContent) || (isRegister && input.name === 'full_name' && input.value.trim())) {
          validateField(form, input, isRegister);
        }
        if (isRegister && input.name === 'password') {
          const confirm = form.querySelector('[name="confirm_password"]');
          if (confirm && confirm.value) validateField(form, confirm, true);
        }
      });
      input.addEventListener('blur', () => validateField(form, input, isRegister));
    });

    form.addEventListener('submit', (event) => {
      let valid = true;
      fields.forEach((input) => {
        if (!validateField(form, input, isRegister)) valid = false;
      });

      if (!valid) {
        event.preventDefault();
        const firstInvalid = form.querySelector('.auth-input-invalid');
        if (firstInvalid) firstInvalid.focus();
        return;
      }

      const submit = form.querySelector('button[type="submit"], button:not([type])');
      if (submit) {
        submit.disabled = true;
        submit.classList.add('auth-submit-loading');
        submit.dataset.originalText = submit.textContent;
        submit.textContent = isRegister ? 'Creating account…' : 'Signing in…';
      }
    });
  });
})();
