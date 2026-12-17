// A mail server for the tests. It keeps what it receives, and refuses a message
// like a provider that wants a login while `refuse` is set.

import net from 'node:net';

export function startSmtp() {
  const server = { received: [], logins: [], refuse: false, port: 0, close: null };
  return new Promise((resolve) => {
    const listener = net.createServer((socket) => {
      let inData = false;
      let buffer = '';
      const say = (line) => socket.write(`${line}\r\n`);
      socket.on('error', () => {});
      socket.on('data', (chunk) => {
        buffer += chunk.toString('utf8');
        if (inData) {
          const end = buffer.indexOf('\r\n.\r\n');
          if (end < 0) return;
          server.received.push(buffer.slice(0, end));
          buffer = buffer.slice(end + 5);
          inData = false;
          say('250 queued');
        }
        let eol;
        while (!inData && (eol = buffer.indexOf('\r\n')) >= 0) {
          const line = buffer.slice(0, eol);
          buffer = buffer.slice(eol + 2);
          const verb = line.slice(0, 4).toUpperCase();
          if (verb === 'EHLO') { say('250-localhost'); say('250 AUTH PLAIN'); }
          else if (verb === 'AUTH') {
            server.logins.push(Buffer.from(line.split(' ')[2] || '', 'base64').toString('utf8').split('\0').pop());
            say('235 ok');
          } else if (verb === 'MAIL' && server.refuse) say('530 5.7.0 Authentication Required');
          else if (verb === 'DATA') { inData = true; say('354 go on'); }
          else if (verb === 'QUIT') { say('221 bye'); socket.end(); }
          else say('250 ok');
        }
      });
      say('220 localhost test server');
    });
    listener.listen(0, '127.0.0.1', () => {
      server.port = listener.address().port;
      server.close = () => listener.close();
      resolve(server);
    });
  });
}
