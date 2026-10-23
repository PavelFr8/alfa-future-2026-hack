// Разбор потока Server-Sent Events. Текст приходит кусками как попало, а наружу
// отдаются только целые события: { type, id, data }. Строки с двоеточием в начале —
// комментарии: сервер шлёт их, чтобы соединение не считалось молчащим.

export function createSseParser(onEvent) {
  let buffer = '';
  let event = emptyEvent();

  function processLine(line) {
    if (line === '') {
      if (event.data.length) {
        onEvent({ type: event.type, id: event.id, data: parseData(event.data.join('\n')) });
      }
      event = emptyEvent();
      return;
    }
    if (line.startsWith(':')) return;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event.type = value;
    else if (field === 'data') event.data.push(value);
    else if (field === 'id') event.id = Number(value);
  }

  return {
    push(chunk) {
      buffer += chunk;
      let newline = buffer.indexOf('\n');
      while (newline !== -1) {
        processLine(buffer.slice(0, newline).replace(/\r$/, ''));
        buffer = buffer.slice(newline + 1);
        newline = buffer.indexOf('\n');
      }
    },
  };
}

function emptyEvent() {
  return { type: 'message', id: null, data: [] };
}

function parseData(text) {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
