# COPIA ESTE CÓDIGO ACTUALIZADO EN LA RASPBERRY, QUE HAS HECHO MÁS DE UN SENSOR
import json
import socket
import signal
import sys
import time
from urllib import request

from grove.display.jhd1802 import JHD1802
from grove.grove_ultrasonic_ranger import GroveUltrasonicRanger
from grove.grove_mini_pir_motion_sensor import GroveMiniPIRMotionSensor
from grove.gpio import GPIO
from grove.grove_servo import GroveServo
import seeed_dht


#lcd = JHD1802() #PuertoI2C
SensorDistancia = GroveUltrasonicRanger(5) #Sensor de distancia al 5
#servo = GroveServo(12) #El servo al PWM
#SensorMovimiento = GroveMiniPIRMotionSensor(16) #El sensor de movimiento en el PIN 16
#SensorHYT = seeed_dht.DHT("11", 18) # Sensor de humedad y temperatura al 18
buzzer = GPIO(22, GPIO.OUT) # El buzzer al 22

#QUEDA EL APARTADO QUE MANDA COSAS A SUPABASE
SUPABASE_URL = "https://<your-project>.supabase.co"
SUPABASE_KEY = "b_secret_<your-key>" 

#                   CAMBIAR    
DISTANCIA_BAND_ROJA = 5.0 # La distancia mínima a partir de la cual se considera bandera roja, cm
DISTANCIA_BAND_AMARILLA = 20.0 # Lo mismo pero para otras banderas
DISTANCIA_BAND_VERDE = 45.0

def detener_prog(sig, frame):
    print("Deteniendo medición....!")
    print("....")
    print("....")
    print("....")
    print("MEDICIÓN DETENIDA")
    buzzer.write(0)
    sys.exit(0)
    
signal.signal(signal.SIGINT, detener_prog)

def medir_distancia():
    print("Midiendo la distancia al mar, pulsa (Ctrl + c) para salir")

    #Obtenemos la distancia
    distancia = SensorDistancia.get_distance()

    #Mostramos el resultado con 2 decimales, en cm.
    print(f"Distancia: {distancia:.2f} cm")
    return distancia
    time.sleep(0.5)

def buzzer_suena(distancia):#PROBAR
    if distancia <= DISTANCIA_BAND_ROJA:
        buzzer.write(1)
    else:
        buzzer.write(0) # apagamos cuando se salga de la distancia

def mov_band_servo():
    #aún nada
    print("nada...")

while True:
    distancia_mar = medir_distancia()

    buzzer_suena(distancia_mar)

