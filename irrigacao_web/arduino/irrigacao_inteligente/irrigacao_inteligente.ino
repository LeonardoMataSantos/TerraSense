#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include "DHT.h"

const char* ssid = "Leonardo";
const char* password = "12345678";

const char* servidor = "http://172.20.10.11:5000";

const unsigned long INTERVALO_MODO_MS    = 500;
const unsigned long INTERVALO_LEITURA_MS = 1000;
const unsigned long INTERVALO_DHT_MS     = 2000;
const unsigned long INTERVALO_ENVIO_MS   = 5000;

const unsigned long TEMPO_ENCHIMENTO_MS   = 0;
const unsigned long DOSE_MS               = 230;
const unsigned long PULSO_MS              = TEMPO_ENCHIMENTO_MS + DOSE_MS;
const unsigned long ESPERA_INFILTRACAO_MS = 30000;

const int MAX_PULSOS_POR_HORA = 6;

const unsigned long MANUAL_MAX_MS = 4000;

#define SOLO_PIN 34
#define RELE 25
#define DHTPIN 4
#define DHTTYPE DHT11

LiquidCrystal_I2C lcd(0x27, 16, 2);
DHT dht(DHTPIN, DHTTYPE);

String statusBomba = "Desligada";
bool bombaLigada = false;

String modoAtual = "automatico";

unsigned long ultimoEnvio = 0;
unsigned long ultimoLoopMillis = 0;
unsigned long ultimaConsultaModo = 0;
unsigned long ultimaLeitura = 0;
unsigned long ultimaLeituraDht = 0;

float temp = 0;
int solo = 0;
bool soloValido = false;

unsigned long iniciosPulsos[MAX_PULSOS_POR_HORA];
int proximoPulso = 0;
int pulsosRegistrados = 0;
bool limitePorHora = false;
bool emPulso = false;
unsigned long inicioPulso = 0;
unsigned long fimEspera = 0;

unsigned long inicioManual = 0;
bool manualEsgotado = false;

unsigned long acionamentos = 0;

const unsigned long TIMEOUT_SERVIDOR_MS = 30000;
unsigned long ultimaRespostaServidor = 0;

bool servidorOnline() {
  return millis() - ultimaRespostaServidor <= TIMEOUT_SERVIDOR_MS;
}

unsigned long ultimaTentativaWifi = 0;
const unsigned long INTERVALO_RECONEXAO_WIFI_MS = 10000;

unsigned long tempoIrrigandoMs = 0;

void setup() {

  Serial.begin(115200);

  Wire.begin(21, 22);

  lcd.init();
  lcd.backlight();

  lcd.setCursor(0,0);
  lcd.print("Iniciando...");

  dht.begin();

  pinMode(RELE, OUTPUT);

  digitalWrite(RELE, LOW);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);

  WiFi.begin(ssid, password);

  lcd.clear();
  lcd.setCursor(0,0);
  lcd.print("Conectando WiFi");

  Serial.print("Conectando WiFi");

  while (WiFi.status() != WL_CONNECTED) {

    delay(500);
    Serial.print(".");
  }

  Serial.println("");
  Serial.println("WiFi conectado!");

  Serial.print("IP: ");
  Serial.println(WiFi.localIP());

  lcd.clear();
  lcd.setCursor(0,0);
  lcd.print("WiFi OK");

  delay(2000);

  lcd.clear();

  ultimoLoopMillis = millis();
  ultimaRespostaServidor = millis();
}

bool modoValido(const String& m) {
  return m == "automatico" || m == "manual_ligar" || m == "manual_desligar" ||
         m == "fuzzy_ligar" || m == "fuzzy_desligar";
}

void definirModo(const String& novo, unsigned long agora) {

  if (novo == modoAtual) return;

  modoAtual = novo;

  if (modoAtual == "manual_ligar") {
    inicioManual = agora;
    manualEsgotado = false;
  }

  Serial.print("Modo atualizado: ");
  Serial.println(modoAtual);
}

void ligarBomba(bool ligar) {

  if (ligar && !bombaLigada) acionamentos++;

  bombaLigada = ligar;
  digitalWrite(RELE, bombaLigada ? HIGH : LOW);
}

void irrigarEmPulsos(bool querIrrigar, unsigned long agora) {

  if (emPulso) {

    if (millis() - inicioPulso >= PULSO_MS) {
      emPulso = false;
      fimEspera = inicioPulso + ESPERA_INFILTRACAO_MS;
      ligarBomba(false);
    } else {
      ligarBomba(true);
    }
    return;
  }

  bool esperaAcabou = (long)(agora - fimEspera) >= 0;

  limitePorHora = pulsosRegistrados >= MAX_PULSOS_POR_HORA &&
                  agora - iniciosPulsos[proximoPulso] < 3600000UL;

  static bool avisoLimite = false;
  if (querIrrigar && esperaAcabou && limitePorHora) {
    if (!avisoLimite) Serial.println("Limite de pulsos por hora atingido - aguardando");
    avisoLimite = true;
  } else {
    avisoLimite = false;
  }

  if (querIrrigar && esperaAcabou && !limitePorHora) {
    emPulso = true;
    ligarBomba(true);
    inicioPulso = millis();

    iniciosPulsos[proximoPulso] = inicioPulso;
    proximoPulso = (proximoPulso + 1) % MAX_PULSOS_POR_HORA;
    if (pulsosRegistrados < MAX_PULSOS_POR_HORA) pulsosRegistrados++;
  } else {
    ligarBomba(false);
  }
}

float trapezio(float x, float a, float b, float c, float d) {
  if (x <= a || x >= d) return 0.0;
  if (x < b) return (x - a) / (b - a);
  if (x <= c) return 1.0;
  return (d - x) / (d - c);
}

bool fuzzyLocalLiga(float soloPct, float tempC) {

  soloPct = constrain(soloPct, 0.0, 100.0);
  tempC = constrain(tempC, -10.0, 60.0);

  float seco     = trapezio(soloPct, -1, 0, 30, 50);
  float moderado = trapezio(soloPct, 30, 50, 60, 80);
  float umido    = trapezio(soloPct, 60, 80, 100, 101);

  float baixa = trapezio(tempC, -10, 0, 18, 24);
  float media = trapezio(tempC, 18, 24, 28, 32);
  float alta  = trapezio(tempC, 28, 32, 50, 60);

  float nao = 0.0, parcial = 0.0, intensa = 0.0;

  intensa = max(intensa, min(seco, alta));
  intensa = max(intensa, min(seco, media));
  parcial = max(parcial, min(seco, baixa));
  parcial = max(parcial, min(moderado, alta));
  nao     = max(nao, min(moderado, media));
  nao     = max(nao, min(moderado, baixa));
  nao     = max(nao, min(umido, alta));
  nao     = max(nao, min(umido, media));
  nao     = max(nao, min(umido, baixa));

  float soma = nao + parcial + intensa;
  if (soma == 0.0) return false;

  float score = (nao * 10.0 + parcial * 50.0 + intensa * 90.0) / soma;

  return score >= 45.0;
}

void aplicarModoBomba(unsigned long agora) {

  if (modoAtual == "manual_ligar") {

    emPulso = false;

    if (!manualEsgotado && agora - inicioManual >= MANUAL_MAX_MS) {
      manualEsgotado = true;
      Serial.println("Tempo maximo do manual atingido - bomba desligada");
    }

    ligarBomba(!manualEsgotado);
    statusBomba = manualEsgotado ? "Desligada (Limite manual)" : "Ligada (Manual)";
  }

  else if (modoAtual == "manual_desligar") {

    emPulso = false;
    ligarBomba(false);
    statusBomba = "Desligada (Manual)";
  }

  else if (modoAtual == "fuzzy_ligar" || modoAtual == "fuzzy_desligar") {

    bool querFuzzy = servidorOnline()
                       ? (modoAtual == "fuzzy_ligar")
                       : (soloValido && fuzzyLocalLiga(solo, temp));
    irrigarEmPulsos(querFuzzy, agora);
    statusBomba = bombaLigada ? "Ligada (Fuzzy)" : (limitePorHora ? "Desligada (Limite por hora)" : "Desligada (Fuzzy)");
  }

  else {

    irrigarEmPulsos(soloValido && solo < 50, agora);
    statusBomba = bombaLigada ? "Ligada" : (limitePorHora ? "Desligada (Limite por hora)" : "Desligada");
  }
}

void enviarAoServidor(unsigned long agora) {

  if (WiFi.status() != WL_CONNECTED) return;

  HTTPClient http;

  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  http.begin(String(servidor) + "/dados");

  http.addHeader("Content-Type", "application/x-www-form-urlencoded");

  String httpRequestData =
    "temperatura=" + String(temp) +
    "&solo=" + String(soloValido ? solo : -1) +
    "&bomba=" + statusBomba +
    "&tempo_irrigando=" + String(tempoIrrigandoMs / 1000.0, 1) +
    "&acionamentos=" + String(acionamentos);

  int httpResponseCode = http.POST(httpRequestData);

  Serial.print("HTTP Response code: ");
  Serial.println(httpResponseCode);

  if (httpResponseCode > 0) {

    ultimaRespostaServidor = millis();

    String resposta = http.getString();
    resposta.trim();

    if (modoValido(resposta)) definirModo(resposta, agora);
  }

  http.end();
}

void consultarModo(unsigned long agora) {

  if (WiFi.status() != WL_CONNECTED) return;

  HTTPClient http;

  http.setConnectTimeout(800);
  http.setTimeout(800);
  http.begin(String(servidor) + "/modo");

  int codigo = http.GET();

  if (codigo == 200) {

    ultimaRespostaServidor = millis();

    String resposta = http.getString();
    resposta.trim();

    if (modoValido(resposta)) definirModo(resposta, agora);
  }

  http.end();
}

void loop() {

  unsigned long agora = millis();
  unsigned long deltaMs = agora - ultimoLoopMillis;
  ultimoLoopMillis = agora;

  if (bombaLigada) {
    tempoIrrigandoMs += deltaMs;
  }

  if (!emPulso && agora - ultimaConsultaModo >= INTERVALO_MODO_MS) {
    ultimaConsultaModo = agora;
    consultarModo(agora);
  }

  if (WiFi.status() != WL_CONNECTED && agora - ultimaTentativaWifi >= INTERVALO_RECONEXAO_WIFI_MS) {
    ultimaTentativaWifi = agora;
    Serial.println("Wi-Fi desconectado - tentando reconectar (modo mantido)");
    WiFi.disconnect();
    WiFi.reconnect();
  }

  if (!emPulso && (agora - ultimaLeituraDht >= INTERVALO_DHT_MS || ultimaLeituraDht == 0)) {

    ultimaLeituraDht = agora;

    float t = dht.readTemperature();

    if (isnan(t)) {
      Serial.println("Erro DHT - mantendo a ultima leitura valida");
    } else {
      temp = t;
    }
  }

  if (!emPulso && (agora - ultimaLeitura >= INTERVALO_LEITURA_MS || ultimaLeitura == 0)) {

    ultimaLeitura = agora;

    int amostras[5];
    for (int k = 0; k < 5; k++) {
      amostras[k] = analogRead(SOLO_PIN);
      delay(2);
    }
    for (int a = 1; a < 5; a++) {
      int v = amostras[a];
      int b = a - 1;
      while (b >= 0 && amostras[b] > v) { amostras[b + 1] = amostras[b]; b--; }
      amostras[b + 1] = v;
    }
    int leitura = amostras[2];

    Serial.print("Leitura bruta: ");
    Serial.println(leitura);

    soloValido = (leitura <= 4000);
    solo = 0;

    if (soloValido) {
      solo = map(leitura, 4095, 1500, 0, 100);
      solo = constrain(solo, 0, 100);
    }

    lcd.setCursor(0,0);

    if (!soloValido) {
      lcd.print("Sensor Fora     ");
    } else if (solo < 50) {
      lcd.print("Solo Seco       ");
    } else if (solo <= 80) {
      lcd.print("Solo Ideal      ");
    } else {
      lcd.print("Encharcado      ");
    }

    lcd.setCursor(0,1);

    char linha[17];
    if (!soloValido) {
      snprintf(linha, sizeof(linha), "T:%2dC %-10s", (int)temp,
               modoAtual == "manual_ligar" ? "Man.ON" : "S/leit");
    } else {
      snprintf(linha, sizeof(linha), "S:%3d%% T:%2dC %s", solo, (int)temp,
               bombaLigada ? "ON " : "   ");
    }
    lcd.print(linha);

    Serial.print("Solo: ");
    Serial.print(soloValido ? String(solo) : "sem leitura");

    Serial.print("% | Temp: ");
    Serial.print(temp);

    Serial.print(" | Bomba: ");
    Serial.print(statusBomba);

    Serial.print(" | Modo: ");
    Serial.print(modoAtual);

    Serial.print(" | Acionamentos: ");
    Serial.print(acionamentos);

    Serial.print(" | Tempo irrigando (s): ");
    Serial.println(tempoIrrigandoMs / 1000.0, 1);
  }

  aplicarModoBomba(agora);

  if (!emPulso && agora - ultimoEnvio >= INTERVALO_ENVIO_MS) {
    ultimoEnvio = agora;
    enviarAoServidor(agora);
  }

  delay(emPulso ? 1 : 20);
}
