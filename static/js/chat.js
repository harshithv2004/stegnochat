(() => {
    const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute("content");
    const currentUserId = Number(document.querySelector('meta[name="current-user-id"]').getAttribute("content"));

    const wsStatusBadge = document.getElementById("wsStatusBadge");
    const chatSidebar = document.getElementById("chatSidebar");
    const chatMain = document.getElementById("chatMain");
    const mobileBackBtn = document.getElementById("mobileBackBtn");

    const newChatUsername = document.getElementById("newChatUsername");
    const startChatBtn = document.getElementById("startChatBtn");
    const registeredUsersList = document.getElementById("registeredUsersList");
    const sidebarAlert = document.getElementById("sidebarAlert");
    const chatListContainer = document.getElementById("chatListContainer");

    const activePartnerAvatar = document.getElementById("activePartnerAvatar");
    const activePartnerName = document.getElementById("activePartnerName");
    const activePartnerSubtitle = document.getElementById("activePartnerSubtitle");
    const messagesContainer = document.getElementById("messagesContainer");

    const composerForm = document.getElementById("composerForm");
    const composerError = document.getElementById("composerError");
    const messageInput = document.getElementById("messageInput");
    const imageInput = document.getElementById("imageInput");
    const imagePreviewStrip = document.getElementById("imagePreviewStrip");
    const imagePreviewThumb = document.getElementById("imagePreviewThumb");
    const imagePreviewName = document.getElementById("imagePreviewName");
    const clearImageBtn = document.getElementById("clearImageBtn");

    const toggleStegoBtn = document.getElementById("toggleStegoBtn");
    const stegoDrawer = document.getElementById("stegoDrawer");
    const hiddenMessageInput = document.getElementById("hiddenMessageInput");
    const passphraseInput = document.getElementById("passphraseInput");
    const sendBtn = document.getElementById("sendBtn");

    const decodeModalEl = document.getElementById("decodeModal");
    const decodeModal = new bootstrap.Modal(decodeModalEl);
    const decodePassphraseGroup = document.getElementById("decodePassphraseGroup");
    const decodePassphraseInput = document.getElementById("decodePassphraseInput");
    const decodeErrorAlert = document.getElementById("decodeErrorAlert");
    const decodeResultBox = document.getElementById("decodeResultBox");
    const decodeResultText = document.getElementById("decodeResultText");
    const confirmDecodeBtn = document.getElementById("confirmDecodeBtn");

    const standaloneDecodeForm = document.getElementById("standaloneDecodeForm");
    const standaloneErrorAlert = document.getElementById("standaloneErrorAlert");
    const standaloneResultBox = document.getElementById("standaloneResultBox");
    const standaloneResultText = document.getElementById("standaloneResultText");

    let activeChatId = null;
    let activePartnerUsername = "";
    let activeDecodeMessageId = null;
    let typingTimeout = null;
    let isCurrentlyTyping = false;
    const renderedMessageIds = new Set();

    // Initialize WebSocket (Socket.IO) connection
    const socket = io({ transports: ["websocket", "polling"] });

    socket.on("connect", () => {
        wsStatusBadge.className = "badge text-bg-success d-none d-md-inline-block";
        wsStatusBadge.innerHTML = `<i class="bi bi-broadcast me-1"></i>WebSocket Live`;
        if (activeChatId) {
            socket.emit("join_chat", { chat_id: activeChatId });
            loadChatHistory(activeChatId, false);
        }
    });

    socket.on("disconnect", () => {
        wsStatusBadge.className = "badge text-bg-warning d-none d-md-inline-block";
        wsStatusBadge.innerHTML = `<i class="bi bi-wifi-off me-1"></i>Reconnecting...`;
    });

    socket.on("new_message", (msg) => {
        if (msg.chat_id !== activeChatId) return;
        appendMessage(msg, true);
        if (msg.sender_id !== currentUserId) {
            activePartnerSubtitle.textContent = "Direct StegoChat Thread";
        }
    });

    socket.on("chat_updated", () => {
        loadChats();
    });

    socket.on("user_typing", (data) => {
        if (data.chat_id !== activeChatId) return;
        activePartnerSubtitle.textContent = data.is_typing
            ? `${data.username} is typing...`
            : "Direct StegoChat Thread";
    });

    function formatTime(isoString) {
        if (!isoString) return "";
        const date = new Date(isoString);
        return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    }

    function escapeText(str) {
        const div = document.createElement("div");
        div.textContent = str;
        return div.innerHTML;
    }

    function showSidebarError(msg) {
        if (!msg) {
            sidebarAlert.classList.add("d-none");
            sidebarAlert.textContent = "";
            return;
        }
        sidebarAlert.textContent = msg;
        sidebarAlert.classList.remove("d-none");
    }

    function showComposerError(msg) {
        if (!msg) {
            composerError.classList.add("d-none");
            composerError.textContent = "";
            return;
        }
        composerError.textContent = msg;
        composerError.classList.remove("d-none");
    }

    async function loadRegisteredUsers() {
        try {
            const res = await fetch("/api/users");
            if (!res.ok) return;
            const data = await res.json();
            registeredUsersList.innerHTML = "";
            data.users.forEach((user) => {
                const opt = document.createElement("option");
                opt.value = user.username;
                registeredUsersList.appendChild(opt);
            });
        } catch (err) {
            console.error("Failed to fetch users:", err);
        }
    }

    async function loadChats() {
        try {
            const res = await fetch("/api/chats");
            if (!res.ok) return;
            const data = await res.json();
            renderChatList(data.chats);
        } catch (err) {
            console.error("Failed to load chats:", err);
        }
    }

    function renderChatList(chats) {
        if (!chats.length) {
            chatListContainer.innerHTML = `
                <div class="p-4 text-center text-muted small">
                    No conversations yet. Enter a username above to start chatting!
                </div>`;
            return;
        }

        chatListContainer.innerHTML = "";
        chats.forEach((chat) => {
            const item = document.createElement("div");
            item.className = `chat-item p-3 d-flex align-items-center gap-3 ${chat.id === activeChatId ? "active" : ""}`;
            item.innerHTML = `
                <div class="avatar-circle">${escapeText(chat.partner_username.charAt(0))}</div>
                <div class="flex-grow-1" style="min-width: 0;">
                    <div class="d-flex justify-content-between align-items-baseline">
                        <span class="fw-semibold text-truncate">${escapeText(chat.partner_username)}</span>
                        <span class="text-muted" style="font-size: 0.7rem;">${formatTime(chat.last_message_at)}</span>
                    </div>
                    <div class="small text-muted text-truncate">
                        ${chat.last_message ? escapeText(chat.last_message) : "No messages yet"}
                    </div>
                </div>
            `;
            item.addEventListener("click", () => selectChat(chat.id, chat.partner_username));
            chatListContainer.appendChild(item);
        });
    }

    async function startNewChat() {
        const username = newChatUsername.value.trim();
        showSidebarError("");
        if (!username) {
            showSidebarError("Enter a username to start a chat.");
            return;
        }

        try {
            const res = await fetch("/api/chats", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({ username }),
            });
            const data = await res.json();
            if (!res.ok) {
                showSidebarError(data.error || "Could not start chat.");
                return;
            }
            newChatUsername.value = "";
            await loadChats();
            selectChat(data.chat.id, data.chat.partner_username);
        } catch (err) {
            showSidebarError("Network error while creating chat.");
        }
    }

    function selectChat(chatId, partnerUsername) {
        if (activeChatId && activeChatId !== chatId) {
            socket.emit("leave_chat", { chat_id: activeChatId });
        }

        activeChatId = chatId;
        activePartnerUsername = partnerUsername;
        renderedMessageIds.clear();
        messagesContainer.innerHTML = "";

        activePartnerAvatar.textContent = partnerUsername.charAt(0);
        activePartnerAvatar.classList.remove("d-none");
        activePartnerName.textContent = partnerUsername;
        activePartnerSubtitle.textContent = "Direct StegoChat Thread";
        composerForm.classList.remove("d-none");

        chatSidebar.classList.add("mobile-hidden");
        chatMain.classList.remove("mobile-hidden");

        socket.emit("join_chat", { chat_id: chatId });
        loadChats();
        loadChatHistory(chatId, true);
    }

    function createMessageElement(msg) {
        const isMine = msg.sender_id !== undefined ? msg.sender_id === currentUserId : Boolean(msg.is_mine);

        const row = document.createElement("div");
        row.className = `msg-row ${isMine ? "mine" : "theirs"}`;

        const bubble = document.createElement("div");
        bubble.className = "msg-bubble";

        if (msg.image_url) {
            const imgWrap = document.createElement("div");
            imgWrap.className = "mb-2";

            const img = document.createElement("img");
            img.src = msg.image_url;
            img.alt = "Carrier image";
            img.className = "msg-image mb-2";
            img.addEventListener("click", () => window.open(msg.image_url, "_blank"));
            imgWrap.appendChild(img);

            const actionRow = document.createElement("div");
            actionRow.className = "d-flex flex-wrap gap-2 align-items-center";

            if (msg.has_hidden_data) {
                const decodeBtn = document.createElement("button");
                decodeBtn.type = "button";
                decodeBtn.className = `btn btn-sm ${isMine ? "btn-light" : "btn-outline-primary"}`;
                decodeBtn.innerHTML = msg.is_encrypted
                    ? `<i class="bi bi-lock-fill me-1"></i>Decode Secret`
                    : `<i class="bi bi-incognito me-1"></i>Decode Secret`;
                decodeBtn.addEventListener("click", () => openDecodeModal(msg.id, msg.is_encrypted));
                actionRow.appendChild(decodeBtn);
            }

            const downloadLink = document.createElement("a");
            downloadLink.href = msg.image_url;
            downloadLink.download = `stego_${msg.id}.png`;
            downloadLink.target = "_blank";
            downloadLink.className = `btn btn-sm ${isMine ? "btn-outline-light" : "btn-outline-secondary"}`;
            downloadLink.innerHTML = `<i class="bi bi-download"></i>`;
            downloadLink.title = "Open / Download PNG";
            actionRow.appendChild(downloadLink);

            imgWrap.appendChild(actionRow);
            bubble.appendChild(imgWrap);
        }

        if (msg.body) {
            const bodyEl = document.createElement("div");
            bodyEl.style.whiteSpace = "pre-wrap";
            bodyEl.textContent = msg.body;
            bubble.appendChild(bodyEl);
        }

        const metaEl = document.createElement("div");
        metaEl.className = "msg-meta text-end";
        metaEl.textContent = formatTime(msg.created_at);
        bubble.appendChild(metaEl);

        row.appendChild(bubble);
        return row;
    }

    function appendMessage(msg, autoScrollIfNearBottom = true) {
        if (renderedMessageIds.has(msg.id)) return;

        if (renderedMessageIds.size === 0) {
            messagesContainer.innerHTML = "";
        }

        const wasNearBottom =
            messagesContainer.scrollHeight - messagesContainer.scrollTop - messagesContainer.clientHeight < 140;

        renderedMessageIds.add(msg.id);
        messagesContainer.appendChild(createMessageElement(msg));

        if (!autoScrollIfNearBottom || wasNearBottom) {
            messagesContainer.scrollTop = messagesContainer.scrollHeight;
        }
    }

    async function loadChatHistory(chatId, scrollToBottom = true) {
        try {
            const lastId = renderedMessageIds.size ? Math.max(...renderedMessageIds) : 0;
            const res = await fetch(`/api/messages/${chatId}?after_id=${lastId}`);
            if (!res.ok) return;
            const data = await res.json();

            if (data.messages.length > 0) {
                data.messages.forEach((msg) => appendMessage(msg, !scrollToBottom));
                if (scrollToBottom) {
                    messagesContainer.scrollTop = messagesContainer.scrollHeight;
                }
            } else if (renderedMessageIds.size === 0) {
                messagesContainer.innerHTML = `
                    <div class="m-auto text-center text-muted small">
                        No messages yet. Say hello or send a secret-embedded PNG!
                    </div>`;
            }
        } catch (err) {
            console.error("Failed to fetch chat history:", err);
        }
    }

    function openDecodeModal(messageId, isEncrypted) {
        activeDecodeMessageId = messageId;
        decodePassphraseInput.value = "";
        decodeErrorAlert.classList.add("d-none");
        decodeResultBox.classList.add("d-none");
        decodeResultText.textContent = "";

        if (isEncrypted) {
            decodePassphraseGroup.classList.remove("d-none");
        } else {
            decodePassphraseGroup.classList.add("d-none");
        }

        decodeModal.show();
        if (!isEncrypted) {
            runChatDecode();
        }
    }

    async function runChatDecode() {
        if (!activeDecodeMessageId) return;
        decodeErrorAlert.classList.add("d-none");
        decodeResultBox.classList.add("d-none");
        confirmDecodeBtn.disabled = true;

        try {
            const res = await fetch("/api/decode", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({
                    message_id: activeDecodeMessageId,
                    passphrase: decodePassphraseInput.value.trim(),
                }),
            });
            const data = await res.json();
            if (!res.ok) {
                if (data.code === "PASSPHRASE_REQUIRED") {
                    decodePassphraseGroup.classList.remove("d-none");
                }
                decodeErrorAlert.textContent = data.error || "Failed to decode image.";
                decodeErrorAlert.classList.remove("d-none");
                return;
            }
            decodeResultText.textContent = data.hidden_message;
            decodeResultBox.classList.remove("d-none");
        } catch (err) {
            decodeErrorAlert.textContent = "Network error while decoding.";
            decodeErrorAlert.classList.remove("d-none");
        } finally {
            confirmDecodeBtn.disabled = false;
        }
    }

    function emitTyping(state) {
        if (!activeChatId || isCurrentlyTyping === state) return;
        isCurrentlyTyping = state;
        socket.emit("typing", { chat_id: activeChatId, is_typing: state });
    }

    // Event Listeners
    startChatBtn.addEventListener("click", startNewChat);
    newChatUsername.addEventListener("focus", loadRegisteredUsers);
    newChatUsername.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
            e.preventDefault();
            startNewChat();
        }
    });

    decodePassphraseInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
            e.preventDefault();
            runChatDecode();
        }
    });

    messageInput.addEventListener("input", () => {
        if (!activeChatId) return;
        emitTyping(true);
        clearTimeout(typingTimeout);
        typingTimeout = setTimeout(() => emitTyping(false), 1500);
    });

    mobileBackBtn.addEventListener("click", () => {
        chatMain.classList.add("mobile-hidden");
        chatSidebar.classList.remove("mobile-hidden");
    });

    toggleStegoBtn.addEventListener("click", () => {
        stegoDrawer.classList.toggle("d-none");
    });

    imageInput.addEventListener("change", () => {
        const file = imageInput.files[0];
        if (!file) {
            imagePreviewStrip.classList.add("d-none");
            imagePreviewStrip.classList.remove("d-flex");
            return;
        }
        imagePreviewName.textContent = file.name;
        imagePreviewThumb.src = URL.createObjectURL(file);
        imagePreviewStrip.classList.remove("d-none");
        imagePreviewStrip.classList.add("d-flex");
        stegoDrawer.classList.remove("d-none");
    });

    clearImageBtn.addEventListener("click", () => {
        imageInput.value = "";
        imagePreviewStrip.classList.add("d-none");
        imagePreviewStrip.classList.remove("d-flex");
    });

    composerForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        showComposerError("");
        if (!activeChatId) return;

        emitTyping(false);
        clearTimeout(typingTimeout);

        const formData = new FormData();
        formData.append("chat_id", activeChatId);
        formData.append("message", messageInput.value.trim());
        formData.append("hidden_message", hiddenMessageInput.value.trim());
        formData.append("passphrase", passphraseInput.value.trim());
        if (imageInput.files[0]) {
            formData.append("image", imageInput.files[0]);
        }

        sendBtn.disabled = true;
        sendBtn.innerHTML = `<span class="spinner-border spinner-border-sm"></span>`;

        try {
            const res = await fetch("/api/send", {
                method: "POST",
                headers: { "X-CSRFToken": csrfToken },
                body: formData,
            });
            const data = await res.json();
            if (!res.ok) {
                showComposerError(data.error || "Failed to send message.");
                return;
            }

            appendMessage(data.message, false);

            messageInput.value = "";
            hiddenMessageInput.value = "";
            passphraseInput.value = "";
            imageInput.value = "";
            imagePreviewStrip.classList.add("d-none");
            imagePreviewStrip.classList.remove("d-flex");
            stegoDrawer.classList.add("d-none");

            loadChats();
        } catch (err) {
            showComposerError("Network error while sending message.");
        } finally {
            sendBtn.disabled = false;
            sendBtn.innerHTML = `<i class="bi bi-send-fill"></i>`;
        }
    });

    confirmDecodeBtn.addEventListener("click", runChatDecode);

    standaloneDecodeForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        standaloneErrorAlert.classList.add("d-none");
        standaloneResultBox.classList.add("d-none");

        const formData = new FormData(standaloneDecodeForm);
        try {
            const res = await fetch("/api/decode-file", {
                method: "POST",
                headers: { "X-CSRFToken": csrfToken },
                body: formData,
            });
            const data = await res.json();
            if (!res.ok) {
                standaloneErrorAlert.textContent = data.error || "Decoding failed.";
                standaloneErrorAlert.classList.remove("d-none");
                return;
            }
            standaloneResultText.textContent = data.hidden_message;
            standaloneResultBox.classList.remove("d-none");
        } catch (err) {
            standaloneErrorAlert.textContent = "Network error while decoding file.";
            standaloneErrorAlert.classList.remove("d-none");
        }
    });

    // Initial load (updates arrive in real-time via Socket.IO WebSockets)
    loadRegisteredUsers();
    loadChats();
})();
