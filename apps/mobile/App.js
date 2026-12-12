// BEYOND STUDIO AI — app Android/iOS (Expo/React Native) sobre a mesma API.
// Esqueleto funcional: login, lista de produções e criação rápida.
// Rode com: npx expo start (defina EXPO_PUBLIC_API_URL para o backend).
import React, {useEffect, useState} from 'react';
import {View, Text, TextInput, Button, FlatList, StyleSheet, Alert} from 'react-native';

const API = process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8000';

export default function App() {
  const [token, setToken] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [title, setTitle] = useState('');
  const [idea, setIdea] = useState('');
  const [productions, setProductions] = useState([]);

  async function api(path, opts = {}) {
    const r = await fetch(API + path, {...opts, headers: {
      'Content-Type': 'application/json',
      ...(token ? {Authorization: 'Bearer ' + token} : {})}});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return r.json();
  }
  async function login() {
    try {
      const d = await api('/api/auth/login', {method: 'POST',
        body: JSON.stringify({email, password})});
      setToken(d.token);
    } catch (e) { Alert.alert('Erro', e.message); }
  }
  async function load() {
    if (token) setProductions(await api('/api/productions').catch(() => []));
  }
  useEffect(() => { load(); }, [token]);

  async function create() {
    try {
      const project = await api('/api/projects', {method: 'POST', body: JSON.stringify({
        title, idea, style: 'cinematografico', aspect: '9:16'})});
      await api(`/api/projects/${project.id}/productions`, {method: 'POST',
        body: JSON.stringify({title, idea, style: 'cinematografico', aspect: '9:16',
          duration_minutes: 5, engine: 'local_preview'})});
      Alert.alert('Produção criada', 'Acompanhe o progresso na lista.');
      load();
    } catch (e) { Alert.alert('Erro', e.message); }
  }

  if (!token) return (
    <View style={s.container}>
      <Text style={s.logo}>BEYOND STUDIO AI</Text>
      <TextInput style={s.input} placeholder="E-mail" placeholderTextColor="#889"
        value={email} onChangeText={setEmail} autoCapitalize="none" />
      <TextInput style={s.input} placeholder="Senha" placeholderTextColor="#889"
        value={password} onChangeText={setPassword} secureTextEntry />
      <Button title="Entrar" color="#ffaa3c" onPress={login} />
    </View>);

  return (
    <View style={s.container}>
      <Text style={s.logo}>BEYOND STUDIO AI</Text>
      <TextInput style={s.input} placeholder="Título" placeholderTextColor="#889"
        value={title} onChangeText={setTitle} />
      <TextInput style={[s.input, {height: 80}]} placeholder="Sua ideia…"
        placeholderTextColor="#889" value={idea} onChangeText={setIdea} multiline />
      <Button title="🎬 Gerar vídeo de 5 min" color="#ffaa3c" onPress={create} />
      <FlatList data={productions} keyExtractor={p => p.id}
        renderItem={({item}) => (
          <Text style={s.item}>{item.title} — {item.status} ({item.progress}%)</Text>)} />
    </View>);
}
const s = StyleSheet.create({
  container: {flex: 1, backgroundColor: '#0a0e1a', padding: 24, paddingTop: 64},
  logo: {color: '#ffaa3c', fontWeight: '900', fontSize: 22, marginBottom: 24},
  input: {backgroundColor: '#121830', color: '#fff', borderRadius: 10,
          padding: 12, marginBottom: 12},
  item: {color: '#eef1ff', paddingVertical: 10, borderBottomColor: '#26305c',
         borderBottomWidth: 1},
});
