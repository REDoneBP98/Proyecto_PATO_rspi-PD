# COPIA ESTE CÓDIGO ACTUALIZADO EN LA RASPBERRY, QUE HAS HECHO MÁS DE UN SENSOR
import json
import socket
import signal
import sys
import time
from enum import Enum
from urllib import request

from grove.display.jhd1802 import JHD1802
from grove.grove_ultrasonic_ranger import GroveUltrasonicRanger
from grove.grove_mini_pir_motion_sensor import GroveMiniPIRMotionSensor
from grove.gpio import GPIO
from grove.grove_servo import GroveServo
from datetime import datetime, timezone
import seeed_dht


lcd = JHD1802() #PuertoI2C
SensorDistancia = GroveUltrasonicRanger(5) #Sensor de distancia al 5
servo = GroveServo(12) #El servo al PWM
SensorMovimiento = GroveMiniPIRMotionSensor(18) #El sensor de movimiento en el PIN 18
SensorHYT = seeed_dht.DHT("11", 16) # Sensor de humedad y temperatura al 16
buzzer = GPIO(22, GPIO.OUT) # El buzzer al 22

class Bandera(Enum):
    VERDE = "Verde"
    AMARILLA = "Amarilla"
    ROJA = "Roja"

#VARIABLES GLOBALES
levantada = None
Ultima_Medicion = 0
TIEMPO_ESPERA = 4

#                   NO TIENEN PORQUE SER LAS DISTANCIAS REALES    
DISTANCIA_BAND_ROJA = 5.0 # La distancia mínima a partir de la cual se considera bandera roja, cm
DISTANCIA_BAND_AMARILLA = 20.0 # Lo mismo pero para otras banderas

POSICION_BAND_VERDE = 5
POSICION_BAND_AMARILLA = 90
POSICION_BAND_ROJA = 170

#QUEDA EL APARTADO QUE MANDA COSAS A SUPABASE
SUPABASE_URL = "https://<your-project>.supabase.co"
SUPABASE_KEY = "b_secret_<your-key>" 

URL = SUPABASE_URL.rstrip("/") + "lo que sea que lleve a la ruta"

fecha_hora_act = datetime.now().isoformat()#Hora española

def save_fact_readings(temp, hum, pir):
    row = {
        "id": 1, #Cambiar
        "measured_At": fecha_hora_act,
        "temp_c": temp,
        "humidity_pct": hum,
        "pir_detected": pir,
        "flag_id": 1 #Cambiar
    }

    req = request.Request(
        URL,
        data=json.dumps(row).encode(),
        method="POST",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
        }
    )

    try:
        request.urlopen(req, timeout=10).close()
        print(f"Data saved, row sended", flush=True)
    except Exception as e:
        print(f"upload failed: {e}", flush=True)

def mostrar_bandera(banderota):
    match banderota:
        case Bandera.VERDE:
            print("Verde=============")
        case Bandera.AMARILLA:
            print("Amarillo----------")
        case Bandera.ROJA:
            print("ROJO-##############")

def detener_prog(sig, frame):
    print("Deteniendo medición....!")
    print("....")
    print("....")
    print("....")
    print("MEDICIÓN DETENIDA")
    buzzer.write(0)
    lcd.clear()
    servo.setAngle(0)
    sys.exit(0)
    
signal.signal(signal.SIGINT, detener_prog)

def medir_distancia():#Medimos la distancia al mar
    print("Midiendo la distancia al mar, pulsa (Ctrl + c) para salir")

    #Obtenemos la distancia
    distancia = SensorDistancia.get_distance()

    #Mostramos el resultado con 2 decimales, en cm.
    print(f"Distancia: {distancia:.2f} cm")
    return distancia

def detect_hum_temp():#Sensor de humedad y temperatura
    humedad, temperatura = SensorHYT.read()

    print (f"Humedad: {humedad} % | Temp: {temperatura}")

    return humedad, temperatura


def declarar_bandera(distancia):
    if distancia <= DISTANCIA_BAND_ROJA:#Bandera roja
        Estado_Bandera = Bandera.ROJA
    elif (distancia <= DISTANCIA_BAND_AMARILLA) and (distancia > DISTANCIA_BAND_ROJA): #Bandera amarilla
        Estado_Bandera = Bandera.AMARILLA
    elif (distancia > DISTANCIA_BAND_AMARILLA): #Bandera verde
        Estado_Bandera = Bandera.VERDE

    return Estado_Bandera

def mover_servo(pos_band):#Si se levanta una bandera y ya esta en esa posición, no se hace nada. Sino, se mueve hasta la misma
    global levantada
    if (pos_band == POSICION_BAND_VERDE) and (levantada != Bandera.VERDE):
        levantada = Bandera.VERDE
        servo.setAngle(POSICION_BAND_VERDE)
    elif (pos_band == POSICION_BAND_AMARILLA) and (levantada != Bandera.AMARILLA):
        levantada = Bandera.AMARILLA
        servo.setAngle(POSICION_BAND_AMARILLA)
    elif (pos_band == POSICION_BAND_ROJA) and (levantada != Bandera.ROJA):
        levantada = Bandera.ROJA
        servo.setAngle(POSICION_BAND_ROJA)
        buzzer.write(0)# Cambiar a 1


def Mostrar_LCD(bandera, temp, hum):
    lcd.clear()

    lcd.setCursor(0, 0)
    lcd.write(f"FLAG: {bandera.value:8}")

    lcd.setCursor(1, 0)
    lcd.write(f"Temp:{temp}C Hum:{hum}%")

def Aviso_Mov_LCD(bandera):#Aviso al detectar movimiento en el mar
    lcd.clear()

    lcd.setCursor(0, 0)
    lcd.write(f"AVISO A BANISTAS")

    lcd.setCursor(1, 0)
    lcd.write(f"BANDERA: {bandera.value:7}")

    time.sleep(2)#Dos segundos de márgen para leer el mensaje

    lcd.clear()
    
    lcd.setCursor(0, 0)
    lcd.write(f"PELIGRO ABANDONA")

    lcd.setCursor(1, 0)
    lcd.write(f"LAS AGUAS")


def mostrar_información(bandera, temp, hum):
    global Detectar_Movimiento
    match bandera:
        case Bandera.VERDE:
            mover_servo(POSICION_BAND_VERDE)
            print("Verde-------------")
            buzzer.write(0)
            Mostrar_LCD(bandera, temp, hum)
        case Bandera.AMARILLA:
            mover_servo(POSICION_BAND_AMARILLA)
            print("Amarillo==========")
            buzzer.write(0)
            Mostrar_LCD(bandera, temp, hum)
        case Bandera.ROJA:
            mover_servo(POSICION_BAND_ROJA)
            print("ROJO-##############")




while True:    
    try:
        ahora = time.time()
        print("=======================================")
        print(f"{ahora}")
        print("=======================================")

        #Esperamos a que la pase el tiempo suficiente para volver a medir la distancia, humedad, temp, y declarar otra bandera
        if(ahora - Ultima_Medicion) >= TIEMPO_ESPERA:
            Ultima_Medicion = ahora #Transofrmamos la última medición en el ahora
            distancia_mar = medir_distancia()# Medimos la distancia al mar
            Bandera_Declarada = declarar_bandera(distancia_mar)# Declaramos la bandera en base a la dustancia
            hum, temp = detect_hum_temp()# Cogemos la humedad y temperatura

            mostrar_información(Bandera_Declarada, temp, hum)
        
        # Ahora movemos la información a los outputs
        
        if Bandera_Declarada == Bandera.ROJA:
            if SensorMovimiento.read() == 1:
                Aviso_Mov_LCD(Bandera_Declarada)
                buzzer.write(0)
                Momento_mov_Detect = time.time()#Esto guarda el momento en el que se ha detectado movimiento
            else:
                buzzer.write(0)
                Mostrar_LCD(Bandera_Declarada, temp, hum)
        else:
            buzzer.write(0)

        time.sleep(1)

    except KeyboardInterrupt:
        lcd.clear()
        buzzer.write(0)
        servo.setAngle(0)