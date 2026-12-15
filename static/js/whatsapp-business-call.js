(() => {
  const panel = document.getElementById('business-call');
  if (!panel) return;

  const start = panel.querySelector('[data-call="start"]');
  const end = panel.querySelector('[data-call="end"]');
  const permission = panel.querySelector('[data-call="permission"]');
  const status = panel.querySelector('[data-call-status]');
  const audio = panel.querySelector('[data-call-audio]');
  let peer, stream, callId, timer;

  async function action(name, fields = {}) {
    const response = await fetch(panel.dataset.url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': document.querySelector('[name="csrfmiddlewaretoken"]').value,
      },
      body: JSON.stringify({action: name, ...fields}),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || 'Service d’appel indisponible.');
    return data;
  }

  function reset() {
    clearTimeout(timer);
    peer?.close();
    stream?.getTracks().forEach(track => track.stop());
    peer = stream = callId = null;
    audio.srcObject = null;
    start.disabled = false;
    end.hidden = true;
  }

  async function hangUp() {
    const id = callId;
    if (id) await action('end', {call_id: id});
    reset();
  }

  async function poll(id, deadline) {
    try {
      const reply = await action('status', {call_id: id});
      if (id !== callId) return;
      if (['ended', 'failed'].includes(reply.status)) {
        reset();
        status.textContent = reply.status === 'failed' ? 'La connexion audio a échoué.' : 'Appel terminé.';
        return;
      }
      if (reply.sdp_answer && !peer.remoteDescription) {
        await peer.setRemoteDescription({type: 'answer', sdp: reply.sdp_answer});
      }
      const connected = reply.status === 'active' && peer.connectionState === 'connected';
      if (connected) status.textContent = 'Appel connecté.';
      if (peer.connectionState === 'failed' || (Date.now() > deadline && !connected)) {
        throw new Error('L’appel n’a pas abouti.');
      }
      timer = setTimeout(() => poll(id, deadline), 1600);
    } catch (error) {
      if (id !== callId) return;
      try {
        await hangUp();
      } catch {
        reset();
        status.textContent = 'Connexion perdue. Vérifie l’état de l’appel dans WhatsApp.';
        return;
      }
      status.textContent = error.message;
    }
  }

  permission?.addEventListener('click', async () => {
    permission.disabled = true;
    try {
      await action('permission');
      status.textContent = 'Demande envoyée. Le contact doit l’accepter avant l’appel.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      permission.disabled = false;
    }
  });

  start.addEventListener('click', async () => {
    if (!navigator.mediaDevices?.getUserMedia || !window.RTCPeerConnection) {
      status.textContent = 'Ce navigateur ne prend pas en charge les appels. Ouvre la conversation dans WhatsApp.';
      return;
    }
    start.disabled = true;
    status.textContent = 'Préparation du microphone…';
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: true, video: false});
      peer = new RTCPeerConnection({iceServers: [{urls: 'stun:stun.l.google.com:19302'}]});
      for (const track of stream.getAudioTracks()) peer.addTrack(track, stream);
      peer.ontrack = event => {
        audio.srcObject = event.streams[0] || new MediaStream([event.track]);
        audio.play().catch(() => { audio.controls = true; });
      };
      await peer.setLocalDescription(await peer.createOffer());
      if (peer.iceGatheringState !== 'complete') {
        await new Promise((resolve, reject) => {
          function onIce() {
            if (peer.iceGatheringState !== 'complete') return;
            clearTimeout(timeout);
            peer.removeEventListener('icegatheringstatechange', onIce);
            resolve();
          }
          const timeout = setTimeout(() => reject(new Error('Connexion réseau audio indisponible.')), 12000);
          peer.addEventListener('icegatheringstatechange', onIce);
          onIce();
        });
      }
      const result = await action('start', {sdp_offer: peer.localDescription.sdp});
      callId = result.call_id;
      status.textContent = 'Connexion de l’appel WhatsApp…';
      end.hidden = false;
      poll(callId, Date.now() + 45000);
    } catch (error) {
      reset();
      status.textContent = error.name === 'NotAllowedError' ? 'Autorise le microphone dans ton navigateur.' : error.message;
    }
  });

  end.addEventListener('click', async () => {
    try {
      await hangUp();
      status.textContent = 'Appel terminé.';
    } catch (error) {
      status.textContent = error.message;
    }
  });

  window.addEventListener('pagehide', () => {
    const id = callId;
    reset();
    if (!id) return;
    fetch(panel.dataset.url, {
      method: 'POST', credentials: 'same-origin', keepalive: true,
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('[name="csrfmiddlewaretoken"]').value},
      body: JSON.stringify({action: 'end', call_id: id}),
    }).catch(() => {});
  });
})();
